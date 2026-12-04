// ============================================================================
// nucleo.cpp - Núcleo de cálculo del analizador de consumo eléctrico
// Examen 3 - IE313 / EE463 (2026-2)
//
// Compilación:  g++ -std=c++17 -O2 nucleo.cpp -o nucleo.exe
// Uso:          nucleo.exe <entrada.csv> <salida.json>
//
// Entrada (CSV, separador coma, punto decimal):
//   línea 1  : delta_t,tarifa            (h , COP/kWh)  -> valores numéricos
//   línea 2..: matriz P seleccionada     (W), una fila por intervalo
//
// Salida (JSON): dimensiones, energía por equipo (kWh), energía total (kWh),
//                costo (COP) y potencia total por intervalo (W).
//
// Códigos de salida: 0 = correcto, 1 = datos inválidos o error de archivo,
//                    2 = uso incorrecto del programa.
//
// Nota: los mensajes se escriben sin tildes a propósito, para que la consola
// de Windows los muestre bien sin depender de la página de códigos.
// ============================================================================

#include <cmath>
#include <cstddef>
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

using Matriz = std::vector<std::vector<double>>;

// Datos leídos del archivo de entrada.
struct Entrada {
    double delta_t = 0.0;  // h
    double tarifa = 0.0;   // COP/kWh
    Matriz potencias;      // W  [filas = intervalos][columnas = equipos]
};

// Resultados calculados por el núcleo.
struct Resultado {
    std::vector<double> energia_por_equipo;   // kWh
    double energia_total = 0.0;               // kWh
    double costo = 0.0;                       // COP
    std::vector<double> potencia_por_intervalo;  // W
};

// ---------------------------------------------------------------------------
// Utilidades de lectura
// ---------------------------------------------------------------------------

// Quita espacios, tabuladores y retornos de carro (archivos de Windows).
std::string recortar(const std::string& texto) {
    const char* blancos = " \t\r\n";
    const std::size_t inicio = texto.find_first_not_of(blancos);
    if (inicio == std::string::npos) return "";
    const std::size_t fin = texto.find_last_not_of(blancos);
    return texto.substr(inicio, fin - inicio + 1);
}

// Separa una línea por comas CONSERVANDO los campos vacíos ("1,2," -> 3 campos).
std::vector<std::string> separar_campos(const std::string& linea) {
    std::vector<std::string> campos;
    std::size_t inicio = 0;
    while (true) {
        const std::size_t coma = linea.find(',', inicio);
        if (coma == std::string::npos) {
            campos.push_back(recortar(linea.substr(inicio)));
            return campos;
        }
        campos.push_back(recortar(linea.substr(inicio, coma - inicio)));
        inicio = coma + 1;
    }
}

// Convierte un campo a número. Exige que TODO el texto sea un número decimal
// finito: rechaza "", "abc", "12abc", "0x1A", "nan", "inf" y "1e999".
double convertir_numero(const std::string& campo, const std::string& contexto) {
    if (campo.empty()) {
        throw std::runtime_error("Valor vacio en " + contexto + ".");
    }
    const char* inicio = campo.c_str();
    char* fin = nullptr;
    const double valor = std::strtod(inicio, &fin);
    const bool consumido = (fin == inicio + campo.size());
    const bool hexadecimal = campo.find_first_of("xX") != std::string::npos;
    if (!consumido || hexadecimal) {
        throw std::runtime_error("Valor no numerico '" + campo + "' en " + contexto + ".");
    }
    if (!std::isfinite(valor)) {
        throw std::runtime_error("Valor no finito (NaN o infinito) '" + campo +
                                 "' en " + contexto + ".");
    }
    return valor;
}

// ---------------------------------------------------------------------------
// Lectura y validación de la entrada
// ---------------------------------------------------------------------------
Entrada leer_entrada(const std::string& ruta) {
    std::ifstream archivo(ruta);
    if (!archivo) {
        throw std::runtime_error("No se pudo abrir el archivo de entrada: " + ruta);
    }

    std::vector<std::string> lineas;
    std::string linea;
    while (std::getline(archivo, linea)) {
        lineas.push_back(linea);
    }
    // Se ignora la marca BOM de UTF-8 que agregan algunos editores de Windows.
    if (!lineas.empty() && lineas[0].rfind("\xEF\xBB\xBF", 0) == 0) {
        lineas[0].erase(0, 3);
    }
    // Las líneas en blanco al FINAL son inofensivas; en medio son un error.
    while (!lineas.empty() && recortar(lineas.back()).empty()) {
        lineas.pop_back();
    }

    if (lineas.empty()) {
        throw std::runtime_error("El archivo de entrada esta vacio.");
    }

    Entrada entrada;

    // Primera línea: delta_t,tarifa
    const std::vector<std::string> parametros = separar_campos(lineas[0]);
    if (parametros.size() != 2) {
        throw std::runtime_error("La primera linea debe ser 'delta_t,tarifa' (2 valores).");
    }
    entrada.delta_t = convertir_numero(parametros[0], "delta_t");
    entrada.tarifa = convertir_numero(parametros[1], "tarifa");
    if (entrada.delta_t <= 0.0) {
        throw std::runtime_error("delta_t debe ser mayor que cero.");
    }
    if (entrada.tarifa < 0.0) {
        throw std::runtime_error("La tarifa no puede ser negativa.");
    }

    if (lineas.size() < 2) {
        throw std::runtime_error("Seleccion vacia: no hay filas de potencias.");
    }

    // Resto de líneas: matriz de potencias.
    std::size_t columnas = 0;
    for (std::size_t n = 1; n < lineas.size(); ++n) {
        const std::string numero_linea = std::to_string(n + 1);
        if (recortar(lineas[n]).empty()) {
            throw std::runtime_error("Fila vacia en la linea " + numero_linea + ".");
        }
        const std::vector<std::string> campos = separar_campos(lineas[n]);
        if (n == 1) {
            columnas = campos.size();
        } else if (campos.size() != columnas) {
            throw std::runtime_error(
                "Tabla no rectangular: la linea " + numero_linea + " tiene " +
                std::to_string(campos.size()) + " valores y se esperaban " +
                std::to_string(columnas) + ".");
        }

        std::vector<double> fila;
        fila.reserve(campos.size());
        for (std::size_t j = 0; j < campos.size(); ++j) {
            const std::string contexto =
                "linea " + numero_linea + ", columna " + std::to_string(j + 1);
            const double potencia = convertir_numero(campos[j], contexto);
            if (potencia < 0.0) {
                throw std::runtime_error("Potencia negativa en " + contexto + ".");
            }
            fila.push_back(potencia);
        }
        entrada.potencias.push_back(fila);
    }
    return entrada;
}

// ---------------------------------------------------------------------------
// Cálculos del modelo
//   E_j       = (delta_t / 1000) * sum_i P_ij     [kWh]
//   E         = sum_j E_j                         [kWh]
//   C         = tarifa * E                        [COP]
//   P_i_total = sum_j P_ij                        [W]
// ---------------------------------------------------------------------------
Resultado calcular(const Entrada& entrada) {
    const std::size_t filas = entrada.potencias.size();
    const std::size_t columnas = entrada.potencias.front().size();

    Resultado r;
    r.energia_por_equipo.assign(columnas, 0.0);
    r.potencia_por_intervalo.assign(filas, 0.0);

    // Primero se acumulan potencias (W) por equipo y por intervalo.
    std::vector<double> suma_por_equipo(columnas, 0.0);
    for (std::size_t i = 0; i < filas; ++i) {
        for (std::size_t j = 0; j < columnas; ++j) {
            suma_por_equipo[j] += entrada.potencias[i][j];
            r.potencia_por_intervalo[i] += entrada.potencias[i][j];
        }
    }

    // W * h / 1000 = kWh
    for (std::size_t j = 0; j < columnas; ++j) {
        r.energia_por_equipo[j] = (entrada.delta_t / 1000.0) * suma_por_equipo[j];
        r.energia_total += r.energia_por_equipo[j];
    }
    r.costo = entrada.tarifa * r.energia_total;

    // Entradas finitas pero enormes pueden desbordar al sumar o multiplicar.
    bool finito = std::isfinite(r.energia_total) && std::isfinite(r.costo);
    for (double potencia : r.potencia_por_intervalo) {
        finito = finito && std::isfinite(potencia);
    }
    if (!finito) {
        throw std::runtime_error("Desbordamiento numerico: los valores son demasiado grandes.");
    }
    return r;
}

// ---------------------------------------------------------------------------
// Escritura de la salida en JSON
// ---------------------------------------------------------------------------
std::string vector_a_json(const std::vector<double>& valores) {
    std::ostringstream salida;
    salida << std::setprecision(17) << '[';
    for (std::size_t k = 0; k < valores.size(); ++k) {
        if (k > 0) salida << ", ";
        salida << valores[k];
    }
    salida << ']';
    return salida.str();
}

void escribir_salida(const std::string& ruta, const Resultado& r) {
    std::ofstream archivo(ruta);
    if (!archivo) {
        throw std::runtime_error("No se pudo crear el archivo de salida: " + ruta);
    }
    archivo << std::setprecision(17);
    archivo << "{\n"
            << "  \"filas\": " << r.potencia_por_intervalo.size() << ",\n"
            << "  \"columnas\": " << r.energia_por_equipo.size() << ",\n"
            << "  \"energia_por_equipo_kwh\": " << vector_a_json(r.energia_por_equipo) << ",\n"
            << "  \"energia_total_kwh\": " << r.energia_total << ",\n"
            << "  \"costo_cop\": " << r.costo << ",\n"
            << "  \"potencia_por_intervalo_w\": " << vector_a_json(r.potencia_por_intervalo) << "\n"
            << "}\n";
    archivo.close();
    if (!archivo) {
        throw std::runtime_error("Fallo al escribir el archivo de salida: " + ruta);
    }
}

// ---------------------------------------------------------------------------
int main(int argc, char* argv[]) {
    if (argc != 3) {
        std::cerr << "Uso: nucleo.exe <entrada.csv> <salida.json>\n";
        return 2;
    }
    try {
        // Protege contra sobrescribir los datos de entrada por error.
        if (std::string(argv[1]) == std::string(argv[2])) {
            throw std::runtime_error("La entrada y la salida deben ser archivos distintos.");
        }
        const Entrada entrada = leer_entrada(argv[1]);
        const Resultado resultado = calcular(entrada);
        escribir_salida(argv[2], resultado);  // solo se escribe si todo es válido
    } catch (const std::exception& error) {
        std::cerr << "Error: " << error.what() << '\n';
        return 1;
    }
    return 0;
}
