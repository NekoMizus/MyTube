"""Start the MyTube API. Use ./start.sh to include the optional website."""

from backend.app import create_api_app

# Keep Flask CLI imports and library management commands working.
create_app = create_api_app


if __name__ == "__main__":
    create_api_app().run(port=5001)
