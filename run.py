import sys
import threading
import webbrowser

from app.web import create_app

HOST, PORT = "127.0.0.1", 5000
app = create_app()

if __name__ == "__main__":
    if "--browser" in sys.argv:
        threading.Timer(1.5, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    app.run(host=HOST, port=PORT, debug=False)
