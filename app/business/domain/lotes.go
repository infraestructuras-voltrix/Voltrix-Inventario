package domain

import (
	"fmt"
	"slices"
	"time"
)

// Límites de las operaciones por lote del contrato (HU-INV-04 y HU-INV-05).
const (
	MaxIDsConsulta    = 200 // POST /activos/consulta
	MaxCambiosPorLote = 100 // POST /activos/actualizaciones-estado
)

// Códigos de error del contrato para los lotes (esquema Error, campo codigo).
const (
	CodigoLoteFueraDeRango = "LOTE_FUERA_DE_RANGO"
	CodigoIDsRepetidos     = "IDS_REPETIDOS"
)

// Origen de un cambio de estado (Cambio.origen del contrato). Si no se informa, es telemetría.
var OrigenesCambio = []string{"telemetria", "mantenimiento", "manual"}

const OrigenPorDefecto = "telemetria"

// Resultado de aplicar un cambio de estado (ResultadoCambio.resultado del contrato).
const (
	ResultadoActualizado        = "actualizado"
	ResultadoSinCambios         = "sin_cambios"
	ResultadoAnterior           = "anterior"
	ResultadoConflicto          = "conflicto"
	ResultadoTransicionInvalida = "transicion_invalida"
	ResultadoDesconocido        = "desconocido"
)

// Resultados lista todos los resultados posibles, en el orden del contrato.
var Resultados = []string{
	ResultadoActualizado, ResultadoSinCambios, ResultadoAnterior,
	ResultadoConflicto, ResultadoTransicionInvalida, ResultadoDesconocido,
}

// transiciones permitidas entre estados operativos (DAS §4 y contrato):
// operativo → en_mantenimiento | fuera_de_servicio; en_mantenimiento → operativo |
// fuera_de_servicio; fuera_de_servicio → en_mantenimiento (vuelve a operar pasando por
// mantenimiento).
var transiciones = map[string][]string{
	"operativo":         {"en_mantenimiento", "fuera_de_servicio"},
	"en_mantenimiento":  {"operativo", "fuera_de_servicio"},
	"fuera_de_servicio": {"en_mantenimiento"},
}

// PuedeTransicionar indica si un activo puede pasar del estado desde al estado hacia.
// Quedarse en el mismo estado no es una transición.
func PuedeTransicionar(desde, hacia string) bool {
	return slices.Contains(transiciones[desde], hacia)
}

// Cambio es un cambio de estado reportado para un activo (esquema Cambio del contrato).
// ActualizadoEn es el instante en que se observó (para Telemetría, la fechaHora de la lectura).
type Cambio struct {
	ID            string
	Estado        string
	ActualizadoEn time.Time
	Origen        string
}

// EstadoVigente es el estado guardado de un activo y desde cuándo rige.
type EstadoVigente struct {
	Estado        string
	ActualizadoEn time.Time
}

// ResultadoCambio es lo que pasó con un cambio (esquema ResultadoCambio del contrato).
// EstadoVigente y ActualizadoEn quedan vacíos cuando el activo es desconocido.
type ResultadoCambio struct {
	ID            string
	Resultado     string
	EstadoVigente string
	ActualizadoEn *time.Time
}

// ResultadoLote es la respuesta de un lote de cambios (esquema ResultadoLote del contrato).
// Resultados conserva la posición de cada cambio en la petición.
type ResultadoLote struct {
	Resultados []ResultadoCambio
	Resumen    map[string]int // una clave por cada valor de Resultados, aunque sea 0
	DuracionMs int64
	Workers    int
}

// ResultadoConsulta es la respuesta de POST /activos/consulta: los activos encontrados en el
// orden pedido y los identificadores que no existen, también en el orden pedido.
type ResultadoConsulta struct {
	Encontrados  []Activo
	Desconocidos []string
}

// Decidir compara un cambio con el estado vigente del activo y devuelve qué debe pasar.
// Es una función pura: el repositorio la llama dentro de la transacción, con la fila ya
// bloqueada (SELECT … FOR UPDATE), y solo escribe si el resultado es ResultadoActualizado.
//
//   - Marca anterior a la vigente                    → anterior (no pisa un estado más nuevo)
//   - Mismo instante y mismo estado (un reenvío)     → sin_cambios (la operación es idempotente)
//   - Mismo instante y otro estado                   → conflicto
//   - Marca posterior y mismo estado                 → sin_cambios (no hay transición)
//   - Marca posterior y transición no permitida      → transicion_invalida
//   - Marca posterior y transición permitida         → actualizado
//
// El caso «activo desconocido» lo resuelve el repositorio antes de llamar a Decidir.
func Decidir(vigente EstadoVigente, cambio Cambio) string {
	switch {
	case cambio.ActualizadoEn.Before(vigente.ActualizadoEn):
		return ResultadoAnterior
	case cambio.ActualizadoEn.Equal(vigente.ActualizadoEn):
		if cambio.Estado == vigente.Estado {
			return ResultadoSinCambios
		}
		return ResultadoConflicto
	case cambio.Estado == vigente.Estado:
		return ResultadoSinCambios
	case !PuedeTransicionar(vigente.Estado, cambio.Estado):
		return ResultadoTransicionInvalida
	default:
		return ResultadoActualizado
	}
}

// Resumir cuenta los resultados por tipo, con todas las claves del contrato presentes.
func Resumir(resultados []ResultadoCambio) map[string]int {
	resumen := make(map[string]int, len(Resultados))
	for _, r := range Resultados {
		resumen[r] = 0
	}
	for _, r := range resultados {
		resumen[r.Resultado]++
	}
	return resumen
}

// ValidarIDs comprueba un lote de identificadores: entre 1 y maximo elementos
// (LOTE_FUERA_DE_RANGO), sin repetidos (IDS_REPETIDOS) y con el formato del contrato
// (SOLICITUD_INVALIDA). campo es el nombre del campo en la petición, para los detalles.
func ValidarIDs(ids []string, maximo int, campo string) error {
	if len(ids) < 1 || len(ids) > maximo {
		return &Error{
			Categoria: ErrSolicitudInvalida, Codigo: CodigoLoteFueraDeRango,
			Mensaje: fmt.Sprintf("El lote debe tener entre 1 y %d elementos; tiene %d.", maximo, len(ids)),
		}
	}
	var invalidos, repetidos []Detalle
	vistos := make(map[string]bool, len(ids))
	for i, id := range ids {
		if !IdentificadorValido(id) {
			invalidos = append(invalidos, Detalle{
				Campo: fmt.Sprintf("%s[%d]", campo, i), Problema: "no cumple el formato de identificador",
			})
			continue
		}
		if vistos[id] {
			repetidos = append(repetidos, Detalle{Campo: fmt.Sprintf("%s[%d]", campo, i), Problema: id + " está repetido"})
		}
		vistos[id] = true
	}
	if len(invalidos) > 0 {
		return Invalido("Hay identificadores con formato inválido.", invalidos...)
	}
	if len(repetidos) > 0 {
		return &Error{
			Categoria: ErrSolicitudInvalida, Codigo: CodigoIDsRepetidos,
			Mensaje: "El lote tiene identificadores repetidos.", Detalles: repetidos,
		}
	}
	return nil
}

// ValidarCambios comprueba un lote de cambios antes de aplicar ninguno (criterio 9 de
// HU-INV-05: un lote inválido no escribe nada). Completa el origen por defecto.
// La zona horaria obligatoria la garantiza la decodificación JSON: time.Time solo acepta
// RFC 3339 con Z u offset.
func ValidarCambios(cambios []Cambio) error {
	ids := make([]string, len(cambios))
	for i, c := range cambios {
		ids[i] = c.ID
	}
	if err := ValidarIDs(ids, MaxCambiosPorLote, "cambios.id"); err != nil {
		return err
	}
	var detalles []Detalle
	for i := range cambios {
		c := &cambios[i]
		if !slices.Contains(EstadosActivo, c.Estado) {
			detalles = append(detalles, Detalle{Campo: fmt.Sprintf("cambios[%d].estado", i), Problema: "estado desconocido"})
		}
		if c.ActualizadoEn.IsZero() {
			detalles = append(detalles, Detalle{Campo: fmt.Sprintf("cambios[%d].actualizadoEn", i), Problema: "es obligatorio"})
		}
		if c.Origen == "" {
			c.Origen = OrigenPorDefecto
		} else if !slices.Contains(OrigenesCambio, c.Origen) {
			detalles = append(detalles, Detalle{Campo: fmt.Sprintf("cambios[%d].origen", i), Problema: "origen desconocido"})
		}
	}
	if len(detalles) > 0 {
		return Invalido("Hay cambios con datos inválidos.", detalles...)
	}
	return nil
}
