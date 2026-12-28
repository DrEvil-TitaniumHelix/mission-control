import os


if __name__ == "__main__":
    os.environ["FLIGHTDECK_QUIET"] = "1"
    import server
    import store

    print(f"Demo at http://127.0.0.1:{store.PORT}/ using {store.DATA}. Press Ctrl+C to stop.")
    try:
        raise SystemExit(server.main())
    except KeyboardInterrupt:
        pass
