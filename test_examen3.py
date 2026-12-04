"""Pruebas automatizadas del Examen 3. Usan el ejecutable REAL de C++.

    g++ -std=c++17 -O2 nucleo.cpp -o nucleo.exe
    python -m unittest -v test_examen3.py
"""

import subprocess
import tempfile
import unittest
from pathlib import Path

from datos import (
    COMANDO_COMPILACION,
    RUTA_NUCLEO,
    RUTA_VERIFICACION,
    ClienteNucleoCPP,
    TablaPotencias,
    parsear_corte,
    parsear_lista_indices,
)

TODOS = [0, 1, 2]


class BasePruebas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not RUTA_NUCLEO.is_file():
            raise RuntimeError(f"Falta nucleo.exe. Compile con: {COMANDO_COMPILACION}")
        cls.tabla = TablaPotencias.desde_csv(RUTA_VERIFICACION)
        cls.cliente = ClienteNucleoCPP()

    def calcular(self, seleccion):
        return self.cliente.calcular(seleccion, 1, 800)

    def assertLista(self, obtenida, esperada):
        self.assertEqual(len(obtenida), len(esperada))
        for a, b in zip(obtenida, esperada):
            self.assertAlmostEqual(a, b, places=9)


class PruebasVerificacion(BasePruebas):
    def test_caso_obligatorio(self):
        r = self.calcular(self.tabla.seleccionar_listas([0, 1, 2, 3], TODOS))
        self.assertLista(r.energia_por_equipo, [0.4, 0.6, 0.2])
        self.assertAlmostEqual(r.energia_total, 1.2)
        self.assertAlmostEqual(r.costo, 960)
        self.assertLista(r.potencia_por_intervalo, [300, 350, 400, 150])

    def test_filas_y_columnas(self):
        s = self.tabla.seleccionar_listas([0, 2], [0, 2])
        self.assertEqual(s.matriz, ((100, 0), (0, 100)))
        r = self.calcular(s)
        self.assertAlmostEqual(r.energia_total, 0.2)
        self.assertAlmostEqual(r.costo, 160)

    def test_listas_conservan_orden(self):
        s = self.tabla.seleccionar_listas([2, 0], [1, 0])
        self.assertEqual(s.matriz, ((300, 0), (200, 100)))
        self.assertEqual(s.equipos, ("Equipo B", "Equipo A"))

    def test_corte(self):
        s = self.tabla.seleccionar_corte(0, 4, 2, TODOS)
        self.assertEqual(s.filas, (0, 2))
        self.assertAlmostEqual(self.calcular(s).energia_total, 0.7)

    def test_mascara(self):
        s = self.tabla.seleccionar_mascara(350, TODOS)
        self.assertEqual(s.filas, (1, 2))      # 350 se incluye (>=)
        r = self.calcular(s)
        self.assertAlmostEqual(r.energia_total, 0.75)
        self.assertAlmostEqual(r.costo, 600)

    def test_mascara_usa_matriz_original(self):
        # Solo se pide el equipo A, pero el filtro usa el total de los tres.
        s = self.tabla.seleccionar_mascara(350, [0])
        self.assertEqual(s.filas, (1, 2))
        self.assertEqual(s.matriz, ((200,), (0,)))

    def test_comparacion_de_dos_selecciones(self):
        a = self.calcular(self.tabla.seleccionar_listas([0, 2], [0, 2]))
        b = self.calcular(self.tabla.seleccionar_mascara(350, TODOS))
        self.assertEqual((a.seleccion.filas, b.seleccion.filas), ((0, 2), (1, 2)))
        self.assertEqual(a.seleccion.equipos, ("Equipo A", "Equipo C"))
        self.assertEqual(b.seleccion.equipos, ("Equipo A", "Equipo B", "Equipo C"))
        self.assertAlmostEqual(b.energia_total - a.energia_total, 0.55)
        self.assertAlmostEqual(b.costo - a.costo, 440)

    def test_un_solo_dato(self):
        r = self.calcular(self.tabla.seleccionar_listas([1], [0]))
        self.assertEqual(r.seleccion.matriz, ((200,),))
        self.assertAlmostEqual(r.energia_total, 0.2)
        self.assertAlmostEqual(r.costo, 160)
        self.assertLista(r.potencia_por_intervalo, [200])

    def test_delta_t_distinto_de_uno(self):
        seleccion = self.tabla.seleccionar_listas([0, 1, 2, 3], TODOS)
        r = self.cliente.calcular(seleccion, 0.5, 800)
        self.assertAlmostEqual(r.energia_total, 0.6)
        self.assertAlmostEqual(r.costo, 480)


class PruebasErroresPython(BasePruebas):
    def test_seleccion_vacia(self):
        casos = (
            lambda: self.tabla.seleccionar_listas([], TODOS),
            lambda: self.tabla.seleccionar_listas([0], []),
            lambda: self.tabla.seleccionar_corte(2, 2, 1, TODOS),
            lambda: self.tabla.seleccionar_mascara(10000, TODOS),
        )
        for caso in casos:
            with self.assertRaisesRegex(ValueError, "vacía"):
                caso()

    def test_indices_y_cortes_invalidos(self):
        casos = (
            lambda: self.tabla.seleccionar_listas([4], TODOS),
            lambda: self.tabla.seleccionar_listas([-1], TODOS),
            lambda: self.tabla.seleccionar_listas([0, 0], TODOS),
            lambda: self.tabla.seleccionar_listas([0], [3]),
            lambda: self.tabla.seleccionar_corte(0, 4, 0, TODOS),
            lambda: self.tabla.seleccionar_corte(0, 4, -1, TODOS),
            lambda: self.tabla.seleccionar_corte(0, 5, 1, TODOS),
            lambda: self.tabla.seleccionar_mascara("nan", TODOS),
            lambda: parsear_lista_indices("0,a"),
            lambda: parsear_corte("0:4:2:1"),
        )
        for caso in casos:
            with self.assertRaises(ValueError):
                caso()

    def test_tablas_invalidas(self):
        for filas in ([[-1, 0]], [[1, 2], [3]], [["abc", 1]], [[float("inf"), 1]], []):
            with self.subTest(filas=filas), self.assertRaises(ValueError):
                TablaPotencias(["A", "B"], filas)

    def test_parametros_invalidos(self):
        seleccion = self.tabla.seleccionar_listas([0], [0])
        for delta_t, tarifa in ((0, 800), (-1, 800), (1, -1), ("nan", 800), (1, "x")):
            with self.subTest(delta_t=delta_t, tarifa=tarifa), self.assertRaises(ValueError):
                self.cliente.calcular(seleccion, delta_t, tarifa)

    def test_error_de_cpp_llega_como_value_error(self):
        with self.assertRaisesRegex(ValueError, "Potencia negativa"):
            self.cliente.ejecutar_texto("1,800\n-1\n")


class PruebasBinarioCPP(BasePruebas):
    """Ejecuta nucleo.exe directamente, sin pasar por las validaciones de Python."""

    def ejecutar(self, contenido):
        with tempfile.TemporaryDirectory() as carpeta:
            Path(carpeta, "e.csv").write_text(contenido, encoding="utf-8")
            proceso = subprocess.run(
                [str(RUTA_NUCLEO), "e.csv", "s.json"], cwd=carpeta,
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
            return proceso, Path(carpeta, "s.json").exists()

    def test_entradas_invalidas(self):
        casos = {
            "archivo vacío": "",
            "sin filas": "1,800\n",
            "potencia negativa": "1,800\n100,-5\n",
            "delta_t cero": "0,800\n100\n",
            "tarifa negativa": "1,-1\n100\n",
            "no rectangular": "1,800\n1,2\n3\n",
            "no numérico": "1,800\nabc\n",
            "número con basura": "1,800\n12abc\n",
            "hexadecimal": "1,800\n0x10\n",
            "NaN": "1,800\nnan\n",
            "infinito": "1,800\ninf\n",
            "campo vacío": "1,800\n1,,2\n",
            "coma final": "1,800\n1,2,\n",
            "fila vacía intermedia": "1,800\n1\n\n2\n",
            "encabezado incompleto": "1\n100\n",
            "desbordamiento": "1,800\n1e308\n1e308\n",
        }
        for nombre, contenido in casos.items():
            with self.subTest(nombre):
                proceso, hay_salida = self.ejecutar(contenido)
                self.assertNotEqual(proceso.returncode, 0)
                self.assertIn("Error", proceso.stderr)
                self.assertFalse(hay_salida)

    def test_formato_de_windows(self):
        proceso, hay_salida = self.ejecutar("﻿1, 800\r\n100 , 200\r\n\r\n")
        self.assertEqual(proceso.returncode, 0, proceso.stderr)
        self.assertTrue(hay_salida)

    def test_argumentos_incorrectos(self):
        proceso = subprocess.run([str(RUTA_NUCLEO)], capture_output=True, text=True, timeout=30)
        self.assertEqual(proceso.returncode, 2)


if __name__ == "__main__":
    unittest.main()
