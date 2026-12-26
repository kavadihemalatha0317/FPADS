"""Production WSGI entry point. Put an HTTPS reverse proxy in front of it."""
import os
from waitress import serve
from app import app

if __name__ == "__main__":
    serve(app, host=os.environ.get("FPADS_BIND", "127.0.0.1"),
          port=int(os.environ.get("FPADS_PORT", "5002")), threads=8)
