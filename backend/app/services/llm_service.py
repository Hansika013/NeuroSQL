import json
import os
import re
import urllib.request
import urllib.error
from typing import Any, Dict, Optional

from dotenv import load_dotenv
import google.generativeai as genai

_configured_key: Optional[str] = None

MODELS = {
    "gemini-2.5-flash": "Gemini 2.5 Flash (Fast, high quality)",
    "groq/openai/gpt-oss-120b": "Groq GPT-OSS 120B (High speed, reliable backup)",
}

DEFAULT_MODEL = "gemini-2.5-flash"
COMPLEX_MODEL = "gemini-2.5-flash"
CHEAP_MODEL = "gemini-2.5-flash"

MISSING_KEY_MESSAGE = (
    "No AI API key is configured. Add GEMINI_API_KEY or GROQ_API_KEY to backend/.env and restart the server."
)


class LLMNotConfigured(RuntimeError):
    pass


def _ensure_configured():
    """Configure the SDK lazily so a key added after import is still picked up."""
    global _configured_key
    load_dotenv()
    key = os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GEMINI_API_KEY_BACKUP", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if not key and not groq_key:
        raise LLMNotConfigured(MISSING_KEY_MESSAGE)
    if key and key != _configured_key:
        genai.configure(api_key=key)
        _configured_key = key


def is_configured() -> bool:
    load_dotenv()
    return bool(
        os.getenv("GEMINI_API_KEY", "").strip()
        or os.getenv("GEMINI_API_KEY_BACKUP", "").strip()
        or os.getenv("GROQ_API_KEY", "").strip()
    )


def resolve_model(model_name: Optional[str], fallback: str = DEFAULT_MODEL) -> str:
    """Only ever hand the API a model we know about."""
    if model_name and model_name in MODELS:
        return model_name
    return fallback if fallback in MODELS else DEFAULT_MODEL


def select_model(query_complexity: str = "simple") -> str:
    if query_complexity == "complex":
        return COMPLEX_MODEL
    return DEFAULT_MODEL


def _generate_groq(prompt: str, model_name: str = "openai/gpt-oss-120b") -> str:
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if not groq_key:
        raise LLMNotConfigured("GROQ_API_KEY is not set.")
    req = urllib.request.Request(
        'https://api.groq.com/openai/v1/chat/completions',
        headers={
            'Authorization': f'Bearer {groq_key}',
            'Content-Type': 'application/json',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
        },
        data=json.dumps({
            'model': model_name,
            'messages': [{'role': 'user', 'content': prompt}],
            'temperature': 0.1
        }).encode('utf-8')
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        return data['choices'][0]['message']['content'].strip()


def _generate(model_name: str, prompt: str) -> str:
    _ensure_configured()

    if model_name and (model_name.startswith("groq/") or model_name.startswith("openai/")):
        groq_model = model_name.replace("groq/", "")
        return _generate_groq(prompt, groq_model)

    gemini_keys = []
    primary = os.getenv("GEMINI_API_KEY", "").strip()
    backup = os.getenv("GEMINI_API_KEY_BACKUP", "").strip()
    if primary:
        gemini_keys.append(primary)
    if backup and backup not in gemini_keys:
        gemini_keys.append(backup)

    last_err = None

    # Try Gemini with available keys
    for key in gemini_keys:
        try:
            genai.configure(api_key=key)
            target_model = model_name if model_name == "gemini-2.5-flash" else DEFAULT_MODEL
            model = genai.GenerativeModel(target_model)
            response = model.generate_content(prompt)
            text = getattr(response, "text", None)
            if text and text.strip():
                return text.strip()
        except Exception as e:
            last_err = e
            continue

    # Seamless fallback to Groq if Gemini hits quota or error
    if os.getenv("GROQ_API_KEY", "").strip():
        try:
            return _generate_groq(prompt)
        except Exception as groq_err:
            last_err = groq_err

    if last_err:
        raise last_err
    raise RuntimeError("Failed to generate response with available models.")


def _strip_sql_fence(text: str) -> str:
    """Pull the SQL out of whatever wrapping the model added."""
    fenced = re.search(r"```(?:sql)?\s*(.*?)```", text, re.S | re.I)
    if fenced:
        text = fenced.group(1)
    text = text.strip()
    # Occasionally the model prefixes a bare label.
    text = re.sub(r"^(?:sql|query)\s*:\s*", "", text, flags=re.I).strip()
    return text.rstrip(";").strip()


def _parse_json(text: str) -> Dict[str, Any]:
    """Parse a JSON reply, tolerating fences and surrounding prose."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S | re.I)
    if fenced:
        text = fenced.group(1)
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start:end + 1])
    raise ValueError("Model did not return valid JSON")


def generate_sql(natural_language: str, schema_context: str, db_type: str,
                 conversation_history: list = None,
                 model_name: str = None) -> Dict[str, Any]:
    if not model_name:
        complexity = "complex" if len(natural_language.split()) > 20 else "simple"
        model_name = select_model(complexity)
    model_name = resolve_model(model_name)

    history_text = ""
    if conversation_history:
        turns = []
        for h in conversation_history[-3:]:
            if not isinstance(h, dict):
                continue
            question = h.get("question")
            sql = h.get("sql")
            if question and sql:
                turns.append(f"Q: {question}\nSQL: {sql}")
        if turns:
            history_text = ("\nPrevious conversation context:\n"
                            + "\n".join(turns) + "\n")

    schema_context = schema_context or "(no schema information available)"

    prompt = f"""You are an expert SQL assistant for {db_type} databases.
{history_text}
Relevant database schema:
{schema_context}

User question: {natural_language}

Generate a valid {db_type} SQL query using only the tables and columns above.
Return ONLY the SQL query, no explanation, no markdown, no code blocks.
SQL:"""

    try:
        sql = _strip_sql_fence(_generate(model_name, prompt))
        if not sql:
            return {"success": False, "error": "The model did not return a query."}
        return {"success": True, "sql": sql, "model_used": model_name}
    except LLMNotConfigured as e:
        return {"success": False, "error": str(e)}
    except Exception as e:
        return {"success": False, "error": str(e)}


def validate_and_correct_sql(sql: str, schema_context: str, db_type: str,
                             error_message: str = None,
                             model_name: str = None) -> Dict[str, Any]:
    model_name = resolve_model(model_name, COMPLEX_MODEL)

    error_context = f"\nThe database rejected it with: {error_message}" if error_message else ""
    prompt = f"""You are an expert {db_type} SQL validator and corrector.

Database schema:
{schema_context}

SQL to validate and correct:
{sql}
{error_context}

Check for:
1. Syntax errors
2. Non-existent tables or columns
3. Wrong {db_type} dialect
4. Unsafe operations (DROP DATABASE, TRUNCATE without WHERE, etc.)

Return a JSON object with:
- "valid": true/false
- "corrected_sql": the corrected SQL (same as input if already valid)
- "issues": list of issues found, as plain strings
- "is_safe": true/false

Return ONLY the JSON, no markdown."""

    fallback = {"success": False, "valid": True, "corrected_sql": sql,
                "issues": [], "is_safe": True}
    try:
        result = _parse_json(_generate(model_name, prompt))
    except LLMNotConfigured as e:
        return {**fallback, "error": str(e)}
    except Exception as e:
        return {**fallback, "error": str(e)}

    corrected = result.get("corrected_sql") or sql
    if isinstance(corrected, str):
        corrected = _strip_sql_fence(corrected) or sql
    else:
        corrected = sql
    return {
        "success": True,
        "valid": bool(result.get("valid", True)),
        "corrected_sql": corrected,
        "issues": _as_string_list(result.get("issues")),
        "is_safe": bool(result.get("is_safe", True)),
    }


def optimize_sql(sql: str, db_type: str, schema_context: str,
                 model_name: str = None) -> Dict[str, Any]:
    model_name = resolve_model(model_name, CHEAP_MODEL)
    prompt = f"""You are a {db_type} query optimization expert.

Schema context:
{schema_context}

Original SQL:
{sql}

Optimize this query for performance without changing its results.
Return JSON with:
- "optimized_sql": the optimized query
- "changes": list of optimizations made, as plain strings
- "explanation": brief explanation

Return ONLY the JSON, no markdown."""

    fallback = {"success": False, "optimized_sql": sql, "changes": [],
                "explanation": ""}
    try:
        result = _parse_json(_generate(model_name, prompt))
    except LLMNotConfigured as e:
        return {**fallback, "error": str(e)}
    except Exception as e:
        return {**fallback, "error": str(e)}

    optimized = result.get("optimized_sql") or sql
    if isinstance(optimized, str):
        optimized = _strip_sql_fence(optimized) or sql
    else:
        optimized = sql
    return {
        "success": True,
        "optimized_sql": optimized,
        "changes": _as_string_list(result.get("changes")),
        "explanation": str(result.get("explanation") or ""),
    }


def explain_sql(sql: str, natural_language: str,
                model_name: str = None) -> Dict[str, Any]:
    model_name = resolve_model(model_name, CHEAP_MODEL)
    prompt = f"""Explain this SQL query in simple, non-technical language.

Original question: {natural_language}
SQL: {sql}

Return JSON with:
- "summary": one sentence summary
- "steps": list of what the query does step by step, as plain strings
- "tables_used": list of tables accessed

Return ONLY the JSON, no markdown."""

    fallback = {"success": False, "summary": "", "steps": [], "tables_used": []}
    try:
        result = _parse_json(_generate(model_name, prompt))
    except LLMNotConfigured as e:
        return {**fallback, "error": str(e)}
    except Exception as e:
        return {**fallback, "error": str(e)}

    return {
        "success": True,
        "summary": str(result.get("summary") or ""),
        "steps": _as_string_list(result.get("steps")),
        "tables_used": _as_string_list(result.get("tables_used")),
    }


def _as_string_list(value) -> list:
    """The model sometimes returns dicts or a bare string where a list is asked for."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, dict):
        return [f"{k}: {v}" for k, v in value.items()]
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                out.append(", ".join(f"{k}: {v}" for k, v in item.items()))
            else:
                out.append(str(item))
        return out
    return [str(value)]
