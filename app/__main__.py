import getpass, os, sys, threading
from . import __version__, auth, plans, play, store, watch, web


def main():
    if sys.argv[1:] == ["reset-password"]:
        config = store.Config()
        new = getpass.getpass("New password (at least 8 characters): ")
        if len(new) < 8:
            sys.exit("Too short, nothing changed.")
        config.update(password=auth.make_hash(new))
        store.write_json("sessions.json", {})
        print("Done. Now restart it: docker compose restart")
        return
    config = store.Config()
    p = plans.Plans(config)
    w = watch.Watch(config, p)
    p.changed = w.changed.set
    app = web.App(config, w, p, play.Player(config, w, p), auth.Sessions())
    threading.Thread(target=w.run, daemon=True).start()
    threading.Thread(target=app.player.ready, daemon=True).start()
    port = int(os.environ.get("PORT", "8080"))
    s = web.serve(app, port)
    print("Streamer TV %s is ready on port %d" % (__version__, port), flush=True)
    s.serve_forever()


main()
