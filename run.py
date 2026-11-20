import os
import sys

# Ensure backend directory is in sys.path so 'app' can be imported from root
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.join(BASE_DIR, 'backend')
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app import create_app

app = create_app()

if __name__ == '__main__':
    print("Starting NeuroSQL on http://localhost:5000")
    app.run(debug=True, host='0.0.0.0', port=5000)
