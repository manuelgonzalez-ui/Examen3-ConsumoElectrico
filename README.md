# Examen 3 - Análisis de consumo eléctrico (C++ + Python)

IE313 / EE463 - Semestre 2026-2

## Equipo y aportes

| Integrante | Nombre | Archivos | Usuario de GitHub |
|---|---|---|---|
| 1 | Juan Manuel | `nucleo.cpp`, `datos.py`, `datos_verificacion.csv` | manuelgonzalez-ui|
| 2 | Ashlyn Camila | `interfaz.py`, `main.py` | _completar_ |
| 3 | Juan Davila | `test_examen3.py`, `requirements.txt`, `README.md` | jdavila-ctrl |

## Requisitos
- Windows con Python 3.9 o superior (incluye Tkinter)
- g++ con soporte de C++17 (por ejemplo MinGW-w64)

## Instalación, compilación y ejecución
Desde la carpeta del proyecto:

```bat
python -m pip install -r requirements.txt
g++ -std=c++17 -O2 nucleo.cpp -o nucleo.exe
python datos.py      :: verificación del motor de datos, sin interfaz
python main.py       :: aplicación gráfica
```

Si `nucleo.exe` falla sin mensaje (faltan DLL de MinGW), compile así:
`g++ -std=c++17 -O2 -static nucleo.cpp -o nucleo.exe`

## Pruebas
```bat
python -m unittest -v test_examen3.py
```
Requieren `nucleo.exe` compilado. Vuelva a compilar si modifica `nucleo.cpp`.

## Arquitectura
```
main.py -> interfaz.py (AplicacionConsumo: vista y eventos)
              |
              v
           datos.py (TablaPotencias: indexadores | ClienteNucleoCPP: puente)
              |  subprocess + archivos temporales
              v
           nucleo.exe (validación y cálculos)
```

## Modelo
P es una matriz de potencias medias [W]: filas = intervalos, columnas = equipos.

- Energía por equipo: `E_j = (delta_t / 1000) * sum_i P_ij` [kWh]
- Energía total: `E = sum_j E_j` [kWh]
- Costo: `C = tarifa * E` [COP]
- Potencia por intervalo: `P_i = sum_j P_ij` [W]

Cada fila conserva la duración `delta_t`, aunque los intervalos no sean seguidos.
Las sumas son sobre las filas y columnas **seleccionadas**.

## Contrato de intercambio Python - C++

Ejecución: `nucleo.exe <entrada.csv> <salida.json>`

**Entrada** (UTF-8, separador coma, punto decimal):
```
1,800            <- delta_t [h], tarifa [COP/kWh]
100,200,0        <- matriz seleccionada [W], N filas x M columnas
200,100,50
```

**Salida** (JSON):

| Clave | Tipo | Unidad |
|---|---|---|
| `filas`, `columnas` | entero (N, M) | - |
| `energia_por_equipo_kwh` | lista de M números | kWh |
| `energia_total_kwh` | número | kWh |
| `costo_cop` | número | COP |
| `potencia_por_intervalo_w` | lista de N números | W |

**Errores:** mensaje en `stderr` (sin tildes) y no se escribe la salida.
Código `1`: datos o archivos inválidos. Código `2`: argumentos incorrectos.
Python convierte cualquier código distinto de 0 en `ValueError`.

Se rechazan: archivo vacío, selección sin filas, tabla no rectangular, valores
no numéricos o vacíos, NaN, infinitos, potencias negativas, `delta_t <= 0`,
tarifa negativa y desbordamiento numérico.

## Formato del CSV de datos
Encabezado con los nombres de los equipos y una fila por intervalo. No lleva
columna de índice: la primera fila de datos es el intervalo 0.
Ver `datos_verificacion.csv`.

## Estructuras e indexadores
La tabla original es una tupla de tuplas (inmutable). Índices desde 0.

| Operación | Método | Reglas |
|---|---|---|
| a) Listas I y J | `seleccionar_listas` | Conserva el orden; todas las combinaciones I x J; sin repetidos |
| b) Corte | `seleccionar_corte` | `inicio:fin:paso`; inicio incluido, fin excluido; `0 <= inicio, fin <= N`; paso > 0 |
| c) Máscara | `seleccionar_mascara` | 1) máscara `total_fila >= umbral` sobre la matriz original; 2) filas; 3) columnas J |

No se admiten selecciones vacías, índices negativos ni fuera de rango.
La suma en Python de la máscara solo sirve para **elegir filas**; los
resultados salen siempre de C++.

## Eventos de la interfaz

| Control | Método | Operación |
|---|---|---|
| Cargar CSV | `evento_cargar` | Lee y valida el archivo |
| Botones de opción a/b/c | `evento_cambiar_modo` | Activa el campo del modo elegido |
| Copiar marcados a columnas J | `evento_copiar_equipos` | Llena J desde la lista |
| Ejecutar núcleo C++ | `evento_ejecutar` | Indexa, llama a `nucleo.exe`, muestra tabla, resultados y gráfica |
| Guardar como A / B | `evento_guardar` | Guarda el resultado actual y compara |
| Exportar resultados | `evento_exportar` | Escribe el CSV de resultados |

## Verificación obligatoria (`delta_t = 1 h`, tarifa `800 COP/kWh`)

| Caso | Resultado esperado |
|---|---|
| Tabla completa | E_A=0,4; E_B=0,6; E_C=0,2; E=1,2 kWh; C=960 COP |
| Filas [0,2], columnas [0,2] | [[100,0],[0,100]]; E=0,2 kWh; C=160 COP |
| Corte 0:4:2 | filas 0 y 2 |
| Máscara 350 W | filas 1 y 2; E=0,75 kWh; C=600 COP |

## Uso de inteligencia artificial
Se usó IA (Claude) para generar una primera versión del código y la
documentación. _Completar por cada integrante: qué revisó, qué aceptó, qué
modificó o descartó y cómo lo validó._
