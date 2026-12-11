"""Human review queue.

  python -m agent.approve list
  python -m agent.approve approve 3 --by "Brandy Murray"
  python -m agent.approve reject 4 --by "Brandy Murray"
"""
import argparse

from . import queue


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["list", "approve", "reject"])
    p.add_argument("id", nargs="?", type=int)
    p.add_argument("--by", default="")
    a = p.parse_args()
    if a.action == "list":
        for r in queue.list_all():
            print(f"#{r['id']:<3} {r['status']:<9} ${r['claimed']:>10,.2f}/mo  owner review: "
                  f"{'yes' if r['needs_owner_review'] else 'no '}  {r['title']}")
        return
    queue.decide(a.id, "APPROVED" if a.action == "approve" else "REJECTED", a.by)
    print(f"proposal {a.id} {a.action}d by {a.by}")


if __name__ == "__main__":
    main()
