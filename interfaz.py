"""Interfaz gráfica (Tkinter/ttk + Matplotlib) del analizador de consumo.

Solo presenta datos y atiende eventos. La indexación la hace datos.py y los
resultados (energía, costo y potencias totales) los calcula nucleo.exe.
"""

import csv
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure

from datos import (
    RUTA_VERIFICACION,
    ClienteNucleoCPP,
    TablaPotencias,
    parsear_corte,
    parsear_lista_indices,
    validar_parametros,
)


def fmt(numero):
    """Formato corto sin ruido de coma flotante (1.2000000000000002 -> 1.2)."""
    return f"{numero:.10g}"


class AplicacionConsumo(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Análisis de consumo eléctrico - Núcleo C++ + Python")
        self.geometry("1150x720")
        self.minsize(950, 640)

        self.tabla = None            # TablaPotencias cargada
        self.cliente = ClienteNucleoCPP()
        self.resultado = None        # último Resultado calculado
        self.comparacion = {"A": None, "B": None}

        self._crear_controles()
        self._crear_pestanas()
        self._precargar_verificacion()

    # ------------------------------------------------------------------ vista
    def _crear_controles(self):
        panel = ttk.Frame(self, padding=10)
        panel.pack(side="left", fill="y")

        ttk.Button(panel, text="Cargar CSV...", command=self.evento_cargar).pack(fill="x")
        self.etiqueta_archivo = ttk.Label(panel, text="", wraplength=270)
        self.etiqueta_archivo.pack(fill="x", pady=(2, 8))

        parametros = ttk.LabelFrame(panel, text="Parámetros", padding=8)
        parametros.pack(fill="x")
        self.var_delta = tk.StringVar(value="1")
        self.var_tarifa = tk.StringVar(value="800")
        for fila, (texto, variable) in enumerate(
            (("delta_t [h]", self.var_delta), ("Tarifa [COP/kWh]", self.var_tarifa))
        ):
            ttk.Label(parametros, text=texto).grid(row=fila, column=0, sticky="w")
            ttk.Entry(parametros, textvariable=variable, width=12).grid(row=fila, column=1, padx=5, pady=2)

        equipos = ttk.LabelFrame(panel, text="Equipos (índice desde 0)", padding=8)
        equipos.pack(fill="x", pady=8)
        self.lista_equipos = tk.Listbox(equipos, height=4, selectmode="extended", exportselection=False)
        self.lista_equipos.pack(fill="x")
        ttk.Button(equipos, text="Copiar marcados a columnas J",
                   command=self.evento_copiar_equipos).pack(fill="x", pady=(4, 0))
        ttk.Label(equipos, text="Columnas J (en el orden deseado):").pack(anchor="w", pady=(6, 0))
        self.var_columnas = tk.StringVar()
        ttk.Entry(equipos, textvariable=self.var_columnas).pack(fill="x")

        filas = ttk.LabelFrame(panel, text="Selección de filas (intervalos)", padding=8)
        filas.pack(fill="x")
        self.var_modo = tk.StringVar(value="listas")
        self.var_filas = tk.StringVar()
        self.var_corte = tk.StringVar()
        self.var_umbral = tk.StringVar(value="350")
        opciones = (
            ("listas", "a) Lista de filas I  (ej. 0,2)", self.var_filas),
            ("corte", "b) Corte inicio:fin:paso", self.var_corte),
            ("mascara", "c) Máscara: total >= umbral [W]", self.var_umbral),
        )
        self.entradas_modo = {}
        for modo, texto, variable in opciones:
            ttk.Radiobutton(filas, text=texto, value=modo, variable=self.var_modo,
                            command=self.evento_cambiar_modo).pack(anchor="w")
            entrada = ttk.Entry(filas, textvariable=variable)
            entrada.pack(fill="x", padx=(20, 0), pady=(0, 4))
            self.entradas_modo[modo] = entrada
        self.evento_cambiar_modo()

        ttk.Button(panel, text="Ejecutar núcleo C++", command=self.evento_ejecutar).pack(fill="x", pady=(10, 2))
        guardar = ttk.Frame(panel)
        guardar.pack(fill="x")
        for nombre in ("A", "B"):
            ttk.Button(guardar, text=f"Guardar como {nombre}",
                       command=lambda n=nombre: self.evento_guardar(n)).pack(side="left", expand=True, fill="x")
        ttk.Button(panel, text="Exportar resultados a CSV...",
                   command=self.evento_exportar).pack(fill="x", pady=2)

    def _crear_pestanas(self):
        self.pestanas = ttk.Notebook(self)
        self.pestanas.pack(side="right", fill="both", expand=True, padx=(0, 10), pady=10)

        # Pestaña 1: datos originales
        pagina_datos = ttk.Frame(self.pestanas, padding=8)
        self.pestanas.add(pagina_datos, text="Datos originales")
        self.tree_original = self._crear_tabla(pagina_datos, alto=20)

        # Pestaña 2: selección y resultados
        pagina_res = ttk.Frame(self.pestanas, padding=8)
        self.pestanas.add(pagina_res, text="Selección y resultados")
        self.pagina_resultados = pagina_res
        ttk.Label(pagina_res, text="Matriz seleccionada [W]").pack(anchor="w")
        self.tree_seleccion = self._crear_tabla(pagina_res, alto=6)
        self.texto_resultados = tk.Text(pagina_res, height=7, wrap="word", state="disabled")
        self.texto_resultados.pack(fill="x", pady=6)
        self.figura = Figure(figsize=(6, 3), layout="constrained")
        self.lienzo = FigureCanvasTkAgg(self.figura, master=pagina_res)
        self.lienzo.get_tk_widget().pack(fill="both", expand=True)

        # Pestaña 3: comparación
        pagina_comp = ttk.Frame(self.pestanas, padding=8)
        self.pestanas.add(pagina_comp, text="Comparación A vs B")
        textos = ttk.Frame(pagina_comp)
        textos.pack(fill="x")
        self.textos_comparacion = {}
        for columna, nombre in enumerate(("A", "B")):
            marco = ttk.LabelFrame(textos, text=f"Selección {nombre}", padding=6)
            marco.grid(row=0, column=columna, sticky="nsew", padx=4)
            textos.columnconfigure(columna, weight=1, uniform="comparacion")
            texto = tk.Text(marco, height=14, width=30, wrap="word", state="disabled")
            texto.pack(fill="both", expand=True)
            self.textos_comparacion[nombre] = texto
        self.figura_comp = Figure(figsize=(6, 3), layout="constrained")
        self.lienzo_comp = FigureCanvasTkAgg(self.figura_comp, master=pagina_comp)
        self.lienzo_comp.get_tk_widget().pack(fill="both", expand=True, pady=(8, 0))

    @staticmethod
    def _crear_tabla(padre, alto):
        marco = ttk.Frame(padre)
        marco.pack(fill="both", expand=True)
        tree = ttk.Treeview(marco, show="headings", height=alto)
        vertical = ttk.Scrollbar(marco, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(marco, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        marco.rowconfigure(0, weight=1)
        marco.columnconfigure(0, weight=1)
        return tree

    @staticmethod
    def _llenar_tabla(tree, filas, columnas, equipos, matriz):
        tree.delete(*tree.get_children())
        ids = ["fila"] + [f"c{k}" for k in range(len(equipos))]
        tree.configure(columns=ids)
        tree.heading("fila", text="Intervalo")
        tree.column("fila", width=80, anchor="center", stretch=False)
        for k, (j, nombre) in enumerate(zip(columnas, equipos)):
            tree.heading(ids[k + 1], text=f"[{j}] {nombre}")
            tree.column(ids[k + 1], width=110, anchor="e")
        for i, fila in zip(filas, matriz):
            tree.insert("", "end", values=[i] + [fmt(p) for p in fila])

    @staticmethod
    def _escribir(widget, contenido):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", contenido)
        widget.configure(state="disabled")

    @staticmethod
    def _describir(r):
        s = r.seleccion
        energias = "\n".join(
            f"  [{j}] {nombre}: {fmt(e)} kWh"
            for j, nombre, e in zip(s.columnas, s.equipos, r.energia_por_equipo)
        )
        return (
            f"{s.descripcion}\n"
            f"Filas: {list(s.filas)}\n"
            f"delta_t = {fmt(r.delta_t)} h, tarifa = {fmt(r.tarifa)} COP/kWh\n"
            f"Energía total: {fmt(r.energia_total)} kWh\n"
            f"Costo: {fmt(r.costo)} COP\n"
            f"Energía por equipo:\n{energias}"
        )

    # ----------------------------------------------------------------- estado
    def _cargar_tabla(self, ruta):
        tabla = TablaPotencias.desde_csv(ruta)   # si falla, se conserva la anterior
        self.tabla = tabla
        self.etiqueta_archivo.configure(
            text=f"{ruta} ({tabla.num_filas} filas x {tabla.num_columnas} equipos)")

        self.lista_equipos.delete(0, "end")
        for j, nombre in tabla.mapa_equipos().items():
            self.lista_equipos.insert("end", f"{j} -> {nombre}")

        self.var_columnas.set(",".join(str(j) for j in range(tabla.num_columnas)))
        self.var_filas.set(",".join(str(i) for i in range(tabla.num_filas)))
        self.var_corte.set(f"0:{tabla.num_filas}:2")
        self._llenar_tabla(self.tree_original, range(tabla.num_filas),
                           range(tabla.num_columnas), tabla.equipos, tabla.potencias)

        # Los resultados de otra tabla ya no son válidos.
        self._limpiar_resultado()
        self.comparacion = {"A": None, "B": None}
        self._actualizar_comparacion()

    def _limpiar_resultado(self):
        self.resultado = None
        self.tree_seleccion.delete(*self.tree_seleccion.get_children())
        self._escribir(self.texto_resultados, "Sin resultados. Pulse 'Ejecutar núcleo C++'.")
        self.figura.clear()
        self.lienzo.draw_idle()

    def _precargar_verificacion(self):
        try:
            self._cargar_tabla(RUTA_VERIFICACION)
        except Exception as error:
            messagebox.showerror("Error al precargar", str(error))

    def _crear_seleccion(self):
        """Traduce los controles a una de las tres operaciones de indexación."""
        if self.tabla is None:
            raise ValueError("Primero cargue un archivo CSV.")
        columnas = parsear_lista_indices(self.var_columnas.get())
        modo = self.var_modo.get()
        if modo == "listas":
            return self.tabla.seleccionar_listas(parsear_lista_indices(self.var_filas.get()), columnas)
        if modo == "corte":
            inicio, fin, paso = parsear_corte(self.var_corte.get())
            return self.tabla.seleccionar_corte(inicio, fin, paso, columnas)
        return self.tabla.seleccionar_mascara(self.var_umbral.get(), columnas)

    # ---------------------------------------------------------------- eventos
    def evento_cargar(self):
        ruta = filedialog.askopenfilename(filetypes=[("CSV", "*.csv"), ("Todos", "*.*")])
        if not ruta:
            return
        try:
            self._cargar_tabla(ruta)
            self.pestanas.select(0)
        except Exception as error:
            messagebox.showerror("Archivo inválido", str(error))

    def evento_cambiar_modo(self):
        for modo, entrada in self.entradas_modo.items():
            entrada.configure(state="normal" if modo == self.var_modo.get() else "disabled")

    def evento_copiar_equipos(self):
        marcados = self.lista_equipos.curselection()
        if not marcados:
            messagebox.showerror("Selección vacía", "Marque al menos un equipo en la lista.")
            return
        self.var_columnas.set(",".join(str(j) for j in marcados))

    def evento_ejecutar(self):
        try:
            delta_t, tarifa = validar_parametros(self.var_delta.get(), self.var_tarifa.get())
            seleccion = self._crear_seleccion()
            resultado = self.cliente.calcular(seleccion, delta_t, tarifa)
        except Exception as error:
            self._limpiar_resultado()   # evita exportar o guardar datos viejos
            messagebox.showerror("No se pudo calcular", str(error))
            return

        self.resultado = resultado
        s = resultado.seleccion
        self._llenar_tabla(self.tree_seleccion, s.filas, s.columnas, s.equipos, s.matriz)
        totales = ", ".join(
            f"[{i}] {fmt(p)}" for i, p in zip(s.filas, resultado.potencia_por_intervalo))
        self._escribir(self.texto_resultados,
                       self._describir(resultado) + f"\nPotencia total por intervalo [W]: {totales}")
        self._graficar_potencia(resultado)
        self.pestanas.select(self.pagina_resultados)

    def _graficar_potencia(self, r):
        self.figura.clear()
        eje = self.figura.add_subplot()
        posiciones = range(len(r.seleccion.filas))
        barras = eje.bar(posiciones, r.potencia_por_intervalo, color="#2a6fbb")
        # Con muchos datos se omiten etiquetas para que no se amontonen.
        salto = max(1, len(r.seleccion.filas) // 20)
        eje.set_xticks(list(posiciones)[::salto], [str(i) for i in r.seleccion.filas][::salto])
        if len(r.seleccion.filas) <= 20:
            eje.bar_label(barras, labels=[fmt(p) for p in r.potencia_por_intervalo])
        eje.set_title("Potencia total por intervalo (equipos seleccionados)")
        eje.set_xlabel("Índice de intervalo (original)")
        eje.set_ylabel("Potencia total [W]")
        eje.margins(y=0.15)
        self.lienzo.draw_idle()

    def evento_guardar(self, nombre):
        if self.resultado is None:
            messagebox.showerror("Sin resultados", "Ejecute el núcleo C++ antes de guardar.")
            return
        self.comparacion[nombre] = self.resultado
        self._actualizar_comparacion()
        self.pestanas.select(2)

    def _actualizar_comparacion(self):
        for nombre, r in self.comparacion.items():
            if r is None:
                texto = "(sin guardar)"
            else:
                equipos = ", ".join(r.seleccion.equipos)
                texto = f"Equipos: {equipos}\n{self._describir(r)}"
            self._escribir(self.textos_comparacion[nombre], texto)

        self.figura_comp.clear()
        guardadas = [(n, r) for n, r in self.comparacion.items() if r is not None]
        if guardadas:
            nombres = [n for n, _ in guardadas]
            graficas = (
                ("Energía total [kWh]", [r.energia_total for _, r in guardadas]),
                ("Costo [COP]", [r.costo for _, r in guardadas]),
            )
            for k, (titulo, valores) in enumerate(graficas, start=1):
                eje = self.figura_comp.add_subplot(1, 2, k)
                barras = eje.bar(nombres, valores,
                                 color=["#2a6fbb" if n == "A" else "#e08a1e" for n in nombres])
                eje.bar_label(barras, labels=[fmt(v) for v in valores])
                eje.set_title(titulo)
                eje.margins(y=0.15)
        self.lienzo_comp.draw_idle()

    def evento_exportar(self):
        if self.resultado is None:
            messagebox.showerror("Sin resultados", "Ejecute el núcleo C++ antes de exportar.")
            return
        ruta = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile="resultados.csv")
        if not ruta:
            return
        try:
            exportar_csv(ruta, self.resultado)
        except OSError as error:
            messagebox.showerror("No se pudo exportar", f"{error}\n¿El archivo está abierto en Excel?")
            return
        messagebox.showinfo("Exportado", f"Resultados guardados en:\n{ruta}")

    def report_callback_exception(self, tipo, valor, traza):
        """Red de seguridad: un error inesperado no cierra la aplicación."""
        messagebox.showerror("Error inesperado", f"{tipo.__name__}: {valor}")


def exportar_csv(ruta, r):
    """Guarda parámetros, selección y resultados del núcleo en un CSV."""
    s = r.seleccion
    with open(ruta, "w", newline="", encoding="utf-8-sig") as archivo:
        w = csv.writer(archivo)
        w.writerow(["Selección", s.descripcion])
        w.writerow(["delta_t [h]", r.delta_t])
        w.writerow(["Tarifa [COP/kWh]", r.tarifa])
        w.writerow([])
        w.writerow(["Intervalo"] + [f"{n} [W]" for n in s.equipos] + ["Potencia total [W]"])
        for i, fila, total in zip(s.filas, s.matriz, r.potencia_por_intervalo):
            w.writerow([i, *fila, total])
        w.writerow([])
        w.writerow(["Índice equipo", "Equipo", "Energía [kWh]"])
        for j, nombre, energia in zip(s.columnas, s.equipos, r.energia_por_equipo):
            w.writerow([j, nombre, fmt(energia)])
        w.writerow([])
        w.writerow(["Energía total [kWh]", fmt(r.energia_total)])
        w.writerow(["Costo [COP]", fmt(r.costo)])
