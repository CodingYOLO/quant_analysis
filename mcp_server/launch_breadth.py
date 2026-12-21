"""Legacy direct STDIO entry. Only the owner-gated supervisor may start a real service."""


def main():
    raise SystemExit("Direct launch disabled. Use the separate personal breadth supervisor.")


if __name__ == "__main__":
    main()
