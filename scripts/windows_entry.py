"""Ponto de entrada estático para PyInstaller (sem console)."""
from autobot.desktop import main

if __name__ == "__main__":
    raise SystemExit(main())
