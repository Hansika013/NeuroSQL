"""Attach the demo SQLite connection to every existing user.

New accounts get this automatically at registration. Run this once to backfill
accounts created before the sample database existed:

    python seed_demo.py
"""
from app import create_app, db  # noqa: F401
from app.models import User
from app.services.sample_data import ensure_demo_connection, ensure_sample_database

app = create_app()

with app.app_context():
    path = ensure_sample_database()
    print(f'Sample database ready at: {path}')

    users = User.query.all()
    if not users:
        print('No users yet. Register an account and it will get the demo '
              'connection automatically.')
    for user in users:
        ensure_demo_connection(user)
        print(f'  demo connection ensured for "{user.username}"')

    print('Done.')
