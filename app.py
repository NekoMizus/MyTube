"""Start both local MyTube services. Each also has its own entry point."""

from threading import Thread

from werkzeug.serving import make_server

from backend.app import create_api_app

# Keep existing Flask CLI imports and library management commands working.
create_app = create_api_app


def run():
    from website.app import create_app as create_website

    website = create_website({"API_URL": "http://127.0.0.1:5001"})
    with make_server("127.0.0.1", 5001, create_api_app(), threaded=True) as backend:
        worker = Thread(target=backend.serve_forever, name="mytube-api", daemon=True)
        worker.start()
        try:
            print("MyTube API listening on http://127.0.0.1:5001/api/v1", flush=True)
            website.run(port=5000, use_reloader=False)
        finally:
            backend.shutdown()
            worker.join()


if __name__ == "__main__":
    run()
