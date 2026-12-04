"""Punto de entrada de la aplicación:  python main.py"""

from interfaz import AplicacionConsumo


def main():
    app = AplicacionConsumo()
    app.mainloop()   # bucle de eventos de Tkinter


if __name__ == "__main__":
    main()
