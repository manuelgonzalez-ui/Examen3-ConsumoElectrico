"""Motor de datos, indexadores y puente Python -> C++.

Examen 3 - IE313 / EE463 (2026-2). Este módulo NO importa Tkinter ni
Matplotlib: se puede probar por completo desde la terminal con

    python datos.py

Convenciones:
    * Todos los índices empiezan en 0.
    * Filas = intervalos de tiempo; columnas = equipos.
    * Potencias en W, delta_t en h, tarifa en COP/kWh.

Las energías y el costo NUNCA se calculan aquí: los calcula nucleo.exe.
"""

import csv
import json
import math
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

CARPETA_PROYECTO = Path(__file__).resolve().parent
RUTA_NUCLEO = CARPETA_PROYECTO / "nucleo.exe"
RUTA_VERIFICACION = CARPETA_PROYECTO / "datos_verificacion.csv"
COMANDO_COMPILACION = "g++ -std=c++17 -O2 nucleo.cpp -o nucleo.exe"


# ---------------------------------------------------------------------------
# Validaciones y lectura de texto escrito por el usuario
# ---------------------------------------------------------------------------
def convertir_numero(valor, nombre):
    """Convierte a float finito o lanza ValueError con un mensaje claro."""
    if isinstance(valor, bool):
        raise ValueError(f"{nombre}: '{valor}' no es un valor numérico.")
    try:
        numero = float(valor)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{nombre}: '{valor}' no es un valor numérico.") from None
    if not math.isfinite(numero):
        raise ValueError(f"{nombre}: no se admiten NaN ni infinitos.")
    return numero


def validar_parametros(delta_t, tarifa):
    """Devuelve (delta_t, tarifa) como float si cumplen el modelo."""
    delta_t = convertir_numero(delta_t, "delta_t")
    tarifa = convertir_numero(tarifa, "Tarifa")
    if delta_t <= 0:
        raise ValueError("delta_t debe ser mayor que cero.")
    if tarifa < 0:
        raise ValueError("La tarifa no puede ser negativa.")
    return delta_t, tarifa


def _convertir_entero(texto, nombre):
    try:
        return int(str(texto).strip())
    except ValueError:
        raise ValueError(f"{nombre}: '{texto}' no es un número entero.") from None


def parsear_lista_indices(texto):
    """'2, 0' -> [2, 0]. Conserva el orden escrito."""
    if not texto.strip():
        raise ValueError("Selección vacía: escriba al menos un índice.")
    return [_convertir_entero(parte, "Índice") for parte in texto.split(",")]


def parsear_corte(texto):
    """'inicio:fin:paso' (o 'inicio:fin', con paso 1) -> (inicio, fin, paso)."""
    partes = texto.split(":")
    if len(partes) not in (2, 3):
        raise ValueError("El corte debe escribirse como inicio:fin:paso.")
    valores = [_convertir_entero(parte, "Corte") for parte in partes]
    if len(valores) == 2:
        valores.append(1)
    return tuple(valores)


# ---------------------------------------------------------------------------
# Selección y resultado
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Seleccion:
    """Submatriz elegida junto con los índices ORIGINALES que la produjeron."""

    filas: tuple        # índices de intervalo en la tabla original
    columnas: tuple     # índices de equipo en la tabla original
    equipos: tuple      # nombres, en el mismo orden que 'columnas'
    matriz: tuple       # potencias [W]
    descripcion: str    # cómo se obtuvo (para reproducirla)


@dataclass(frozen=True)
class Resultado:
    """Resultados devueltos por el núcleo C++ para una selección."""

    seleccion: Seleccion
    delta_t: float                  # h
    tarifa: float                   # COP/kWh
    energia_por_equipo: tuple       # kWh
    energia_total: float            # kWh
    costo: float                    # COP
    potencia_por_intervalo: tuple   # W


# ---------------------------------------------------------------------------
# Tabla de potencias e indexadores
# ---------------------------------------------------------------------------
class TablaPotencias:
    """Matriz ORIGINAL de potencias. Es inmutable (tuplas): ninguna selección
    la modifica, así que la máscara siempre parte de los datos originales."""

    def __init__(self, equipos, potencias):
        nombres = tuple(str(nombre).strip() for nombre in equipos)
        if not nombres:
            raise ValueError("La tabla está vacía: no hay equipos.")
        if any(not nombre for nombre in nombres):
            raise ValueError("Hay un equipo sin nombre en el encabezado.")
        if len(set(nombres)) != len(nombres):
            raise ValueError("Hay nombres de equipo repetidos.")

        filas = []
        for i, fila in enumerate(potencias):
            if len(fila) != len(nombres):
                raise ValueError(
                    f"Tabla no rectangular: la fila {i} tiene {len(fila)} "
                    f"valores y se esperaban {len(nombres)}."
                )
            fila_numerica = []
            for j, valor in enumerate(fila):
                potencia = convertir_numero(valor, f"Fila {i}, columna {j}")
                if potencia < 0:
                    raise ValueError(f"Fila {i}, columna {j}: potencia negativa.")
                fila_numerica.append(potencia)
            filas.append(tuple(fila_numerica))
        if not filas:
            raise ValueError("La tabla está vacía: no hay filas de potencias.")

        self._equipos = nombres
        self._potencias = tuple(filas)

    @classmethod
    def desde_csv(cls, ruta):
        """Lee un CSV: encabezado con nombres de equipos y una fila por intervalo."""
        try:
            with open(ruta, newline="", encoding="utf-8-sig") as archivo:
                filas = list(csv.reader(archivo))
        except UnicodeDecodeError:
            raise ValueError("El archivo no está en UTF-8. Guárdelo como CSV UTF-8.") from None
        except (OSError, csv.Error) as error:
            raise ValueError(f"No se pudo leer el archivo: {error}") from None

        # Se ignoran las líneas vacías del final (no las intermedias).
        while filas and not any(celda.strip() for celda in filas[-1]):
            filas.pop()
        if not filas:
            raise ValueError("El archivo CSV está vacío.")

        encabezado = filas[0]
        if all(_es_numero(celda) for celda in encabezado):
            raise ValueError(
                "Falta el encabezado: la primera línea debe tener los nombres de los equipos."
            )
        return cls(encabezado, filas[1:])

    # --- Consultas ---------------------------------------------------------
    @property
    def equipos(self):
        return self._equipos

    @property
    def potencias(self):
        return self._potencias

    @property
    def num_filas(self):
        return len(self._potencias)

    @property
    def num_columnas(self):
        return len(self._equipos)

    def mapa_equipos(self):
        """Relación visible índice -> nombre de equipo."""
        return dict(enumerate(self._equipos))

    # --- Validación de índices --------------------------------------------
    @staticmethod
    def _validar_indices(indices, limite, nombre):
        indices = tuple(indices)
        if not indices:
            raise ValueError(f"Selección vacía: no se eligieron {nombre}.")
        for indice in indices:
            if isinstance(indice, bool) or not isinstance(indice, int):
                raise ValueError(f"Índice de {nombre} no entero: {indice!r}.")
            if not 0 <= indice < limite:
                raise ValueError(
                    f"Índice de {nombre} fuera de rango: {indice} (válidos: 0 a {limite - 1})."
                )
        # Un índice repetido contaría dos veces la misma energía.
        if len(set(indices)) != len(indices):
            raise ValueError(f"Hay índices de {nombre} repetidos.")
        return indices

    def _construir(self, filas, columnas, descripcion):
        """Producto I x J: la celda (a, b) es P[I[a]][J[b]]."""
        matriz = tuple(
            tuple(self._potencias[i][j] for j in columnas) for i in filas
        )
        return Seleccion(
            filas=filas,
            columnas=columnas,
            equipos=tuple(self._equipos[j] for j in columnas),
            matriz=matriz,
            descripcion=descripcion,
        )

    # --- INDEXACIÓN a): filas y columnas explícitas -------------------------
    def seleccionar_listas(self, filas, columnas):
        """Listas explícitas I y J. Se conserva el orden dado y se toman TODAS
        las combinaciones I x J (no parejas I[k], J[k]).

        Ejemplo: I=[0, 2], J=[0, 2] -> [[P00, P02], [P20, P22]]
        """
        filas = self._validar_indices(filas, self.num_filas, "filas")
        columnas = self._validar_indices(columnas, self.num_columnas, "columnas")
        descripcion = f"Listas: I={list(filas)}, J={list(columnas)}"
        return self._construir(filas, columnas, descripcion)

    # --- INDEXACIÓN b): corte (slicing) -------------------------------------
    def seleccionar_corte(self, inicio, fin, paso, columnas):
        """Corte inicio:fin:paso sobre las filas: inicio INCLUIDO, fin EXCLUIDO
        y paso entero positivo. A diferencia del slicing nativo de Python, los
        límites fuera de rango o negativos se rechazan (no se recortan).

        Ejemplo: 0:4:2 -> filas 0 y 2.
        """
        for nombre, valor in (("inicio", inicio), ("fin", fin), ("paso", paso)):
            if isinstance(valor, bool) or not isinstance(valor, int):
                raise ValueError(f"El {nombre} del corte debe ser entero.")
        if paso <= 0:
            raise ValueError("El paso del corte debe ser un entero positivo.")
        n = self.num_filas
        if not 0 <= inicio <= n:
            raise ValueError(f"Inicio del corte fuera de límites: {inicio} (0 a {n}).")
        if not 0 <= fin <= n:
            raise ValueError(f"Fin del corte fuera de límites: {fin} (0 a {n}).")

        todas = tuple(range(n))
        filas = todas[inicio:fin:paso]          # <- operación de slicing
        if not filas:
            raise ValueError(f"Selección vacía: el corte {inicio}:{fin}:{paso} no tiene filas.")
        columnas = self._validar_indices(columnas, self.num_columnas, "columnas")
        descripcion = f"Corte: filas {inicio}:{fin}:{paso}, J={list(columnas)}"
        return self._construir(filas, columnas, descripcion)

    # --- INDEXACIÓN c): máscara booleana ------------------------------------
    def mascara_por_umbral(self, umbral):
        """Lista de True/False, una por fila de la matriz ORIGINAL:
        True si la potencia total de TODOS los equipos >= umbral [W]."""
        umbral = convertir_numero(umbral, "Umbral")
        return [math.fsum(fila) >= umbral for fila in self._potencias]

    def seleccionar_mascara(self, umbral, columnas):
        """Orden (importante para reproducir el filtro):
            1. Se construye la máscara con la matriz ORIGINAL (todas las columnas).
            2. Se eligen las filas donde la máscara es True.
            3. DESPUÉS se seleccionan las columnas J.
        Por eso cambiar J no cambia las filas filtradas.
        """
        mascara = self.mascara_por_umbral(umbral)
        filas = tuple(i for i, cumple in enumerate(mascara) if cumple)
        if not filas:
            raise ValueError(
                f"Selección vacía: ninguna fila tiene potencia total >= {float(umbral):g} W."
            )
        columnas = self._validar_indices(columnas, self.num_columnas, "columnas")
        descripcion = f"Máscara: total original >= {float(umbral):g} W, J={list(columnas)}"
        return self._construir(filas, columnas, descripcion)


def _es_numero(texto):
    try:
        float(texto)
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Puente con el núcleo C++
# ---------------------------------------------------------------------------
class ClienteNucleoCPP:
    """Ejecuta nucleo.exe con subprocess e intercambia archivos temporales."""

    def __init__(self, ruta_ejecutable=RUTA_NUCLEO, tiempo_limite=30):
        self.ruta_ejecutable = Path(ruta_ejecutable).resolve()
        self.tiempo_limite = tiempo_limite   # segundos

    def calcular(self, seleccion, delta_t, tarifa):
        """Envía la selección al núcleo C++ y devuelve un Resultado."""
        if seleccion is None or not seleccion.matriz or not seleccion.matriz[0]:
            raise ValueError("Selección vacía: no hay datos para calcular.")
        delta_t, tarifa = validar_parametros(delta_t, tarifa)

        # repr() conserva toda la precisión de cada float.
        lineas = [f"{delta_t!r},{tarifa!r}"]
        lineas += [",".join(repr(p) for p in fila) for fila in seleccion.matriz]
        datos = self.ejecutar_texto("\n".join(lineas) + "\n")

        try:
            if (datos["filas"], datos["columnas"]) != (len(seleccion.filas), len(seleccion.columnas)):
                raise ValueError("Las dimensiones devueltas por el núcleo no coinciden.")
            return Resultado(
                seleccion=seleccion,
                delta_t=delta_t,
                tarifa=tarifa,
                energia_por_equipo=tuple(datos["energia_por_equipo_kwh"]),
                energia_total=datos["energia_total_kwh"],
                costo=datos["costo_cop"],
                potencia_por_intervalo=tuple(datos["potencia_por_intervalo_w"]),
            )
        except KeyError as error:
            raise ValueError(f"Respuesta incompleta del núcleo C++: falta {error}.") from None

    def ejecutar_texto(self, contenido_csv):
        """Escribe el CSV de entrada, ejecuta el núcleo y devuelve el JSON como
        diccionario. Todo error de C++ se convierte en ValueError."""
        if not self.ruta_ejecutable.is_file():
            raise FileNotFoundError(
                f"No se encontró {self.ruta_ejecutable.name}. Compile primero con:\n"
                f"{COMANDO_COMPILACION}"
            )

        with tempfile.TemporaryDirectory() as carpeta:
            entrada = Path(carpeta) / "entrada.csv"
            salida = Path(carpeta) / "salida.json"
            entrada.write_text(contenido_csv, encoding="utf-8")

            # Se usan nombres relativos (cwd=carpeta) para evitar problemas con
            # tildes o espacios en las rutas de usuario de Windows.
            try:
                proceso = subprocess.run(
                    [str(self.ruta_ejecutable), entrada.name, salida.name],
                    cwd=carpeta,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.tiempo_limite,
                )
            except subprocess.TimeoutExpired:
                raise ValueError("El núcleo C++ tardó demasiado en responder.") from None
            except OSError as error:
                raise ValueError(f"No se pudo ejecutar el núcleo C++: {error}") from None

            if proceso.returncode != 0:
                mensaje = proceso.stderr.strip() or (
                    "el programa terminó sin mensaje. En Windows pruebe recompilar "
                    "agregando la opción -static."
                )
                raise ValueError(f"Núcleo C++ (código {proceso.returncode}): {mensaje}")

            try:
                return json.loads(salida.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise ValueError(f"No se pudo leer la salida del núcleo C++: {error}") from None


# ---------------------------------------------------------------------------
# Verificación por terminal del caso obligatorio:  python datos.py
# ---------------------------------------------------------------------------
def _mostrar(titulo, r):
    s = r.seleccion
    print(f"\n=== {titulo} ===")
    print(f"  {s.descripcion}")
    print(f"  Filas seleccionadas: {list(s.filas)}")
    print(f"  Equipos: {', '.join(f'{j}={n}' for j, n in zip(s.columnas, s.equipos))}")
    print(f"  Submatriz [W]: {[list(f) for f in s.matriz]}")
    print("  Energía por equipo [kWh]: "
          + ", ".join(f"{n}={e:.6g}" for n, e in zip(s.equipos, r.energia_por_equipo)))
    print(f"  Energía total: {r.energia_total:.6g} kWh   Costo: {r.costo:.6g} COP")
    print(f"  Potencia total por intervalo [W]: {[round(p, 6) for p in r.potencia_por_intervalo]}")


def main():
    """Devuelve 0 si todos los valores coinciden con el enunciado."""
    comprobaciones = []

    def comprobar(nombre, obtenido, esperado):
        iguales = len(obtenido) == len(esperado) and all(
            math.isclose(a, b, abs_tol=1e-9) for a, b in zip(obtenido, esperado)
        )
        comprobaciones.append(iguales)
        print(f"  [{'OK' if iguales else 'FALLA'}] {nombre}: esperado {esperado}")

    try:
        tabla = TablaPotencias.desde_csv(RUTA_VERIFICACION)
        cliente = ClienteNucleoCPP()
        todas_columnas = list(range(tabla.num_columnas))

        print("Mapa índice -> equipo:", tabla.mapa_equipos())

        r = cliente.calcular(tabla.seleccionar_listas([0, 1, 2, 3], todas_columnas), 1, 800)
        _mostrar("Caso obligatorio (delta_t = 1 h, tarifa = 800 COP/kWh)", r)
        comprobar("energías A, B, C", r.energia_por_equipo, (0.4, 0.6, 0.2))
        comprobar("total y costo", (r.energia_total, r.costo), (1.2, 960))

        r = cliente.calcular(tabla.seleccionar_listas([0, 2], [0, 2]), 1, 800)
        _mostrar("a) Filas [0, 2] y columnas [0, 2]", r)
        comprobar("submatriz", [p for f in r.seleccion.matriz for p in f], (100, 0, 0, 100))
        comprobar("energía y costo", (r.energia_total, r.costo), (0.2, 160))

        r = cliente.calcular(tabla.seleccionar_corte(0, 4, 2, todas_columnas), 1, 800)
        _mostrar("b) Corte 0:4:2", r)
        comprobar("filas", r.seleccion.filas, (0, 2))

        print("\n  Máscara (umbral 350 W):", tabla.mascara_por_umbral(350))
        r = cliente.calcular(tabla.seleccionar_mascara(350, todas_columnas), 1, 800)
        _mostrar("c) Máscara con umbral 350 W", r)
        comprobar("filas", r.seleccion.filas, (1, 2))
        comprobar("energía y costo", (r.energia_total, r.costo), (0.75, 600))
    except (ValueError, FileNotFoundError) as error:
        print("ERROR:", error)
        return 1

    print("\n=== Error propagado desde C++ (potencia negativa) ===")
    try:
        cliente.ejecutar_texto("1,800\n100,-5\n")
        comprobaciones.append(False)
        print("  [FALLA] el núcleo aceptó una potencia negativa")
    except ValueError as error:
        comprobaciones.append(True)
        print("  [OK]", error)

    print(f"\nResultado: {sum(comprobaciones)}/{len(comprobaciones)} comprobaciones correctas.")
    return 0 if all(comprobaciones) else 1


if __name__ == "__main__":
    raise SystemExit(main())
