import argparse
import json
import sys
import time
import urllib.error
import urllib.request

DEFAULT_URL = "[http://127.0.0.1:8000/notifications](http://127.0.0.1:8000/notifications)"
PRODUCTEURS = [
    ("shop", "statut", "Commande {} expediee"),
    ("chat", "message", "Nouveau message n{}"),
    ("agenda", "evenement", "Reunion n{} a 14h"),
]

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Simulation de producteurs P24 Notifications")
    parser.add_argument("--url", default=DEFAULT_URL, help="Endpoint POST /notifications")
    parser.add_argument("--user", default="user42", help="Identifiant utilisateur cible")
    parser.add_argument("--count", type=int, default=30, help="Nombre de notifications a envoyer")
    parser.add_argument("--delay", type=float, default=0.5, help="Pause entre deux envois (secondes)")
    return parser.parse_args()

def main() -> int:
    args = parse_args()
    if args.count < 1:
        print("Le nombre de notifications (--count) doit etre >= 1.", file=sys.stderr)
        return 2

    ok = 0
    errors = 0
    started = time.perf_counter()

    for i in range(1, args.count + 1):
        source, type_, modele = PRODUCTEURS[i % len(PRODUCTEURS)]
        corps = {
            "user": args.user,
            "type": type_,
            "msg": modele.format(i),
            "source": source,
        }
        req = urllib.request.Request(
            args.url,
            data=json.dumps(corps).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as rep:
                data = json.loads(rep.read())
                ok += 1
                print(f"{i:02d} OK  id={data['id']} abonnes={data['abonnes']}")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
            errors += 1
            print(f"{i:02d} ERREUR : {exc}")

        if i < args.count and args.delay > 0:
            time.sleep(args.delay)

    elapsed = time.perf_counter() - started
    print(f"Termine : {ok}/{args.count} notifications envoyees ({errors} erreur(s)) en {elapsed:.2f}s")
    return 0 if errors == 0 else 1

if __name__ == "__main__":
    raise SystemExit(main())
