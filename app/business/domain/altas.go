package domain

import (
	"slices"
	"time"
)

// EstadoInicial es el estado de un activo que se registra sin indicarlo (contrato, ActivoAlta).
const EstadoInicial = "operativo"

// ActivoNuevo es un activo por registrar (esquema ActivoAlta del contrato). El servidor asigna
// ActualizadoEn al guardarlo.
type ActivoNuevo struct {
	ID                 string
	PlantaID           string
	Tipo               string
	Estado             string // vacío: EstadoInicial
	CapacidadNominalKw float64
	FechaInstalacion   *time.Time // opcional; solo fecha
}

// ValidarActivoNuevo comprueba el activo contra el contrato y completa el estado por defecto.
// Que la planta exista lo comprueba el repositorio al guardarlo (PlantaDesconocida).
func ValidarActivoNuevo(a *ActivoNuevo) error {
	if a.Estado == "" {
		a.Estado = EstadoInicial
	}
	var detalles []Detalle
	if !IdentificadorValido(a.ID) {
		detalles = append(detalles, Detalle{Campo: "id", Problema: "no cumple el formato de identificador"})
	}
	if !IdentificadorValido(a.PlantaID) {
		detalles = append(detalles, Detalle{Campo: "plantaId", Problema: "no cumple el formato de identificador"})
	}
	if !slices.Contains(TiposActivo, a.Tipo) {
		detalles = append(detalles, Detalle{Campo: "tipo", Problema: "debe ser panel_solar, turbina o banco_baterias"})
	}
	if !slices.Contains(EstadosActivo, a.Estado) {
		detalles = append(detalles, Detalle{Campo: "estado", Problema: "debe ser operativo, en_mantenimiento o fuera_de_servicio"})
	}
	if !(a.CapacidadNominalKw > 0) {
		detalles = append(detalles, Detalle{Campo: "capacidadNominalKw", Problema: "debe ser mayor que 0"})
	}
	if len(detalles) > 0 {
		return Invalido("El activo no es válido.", detalles...)
	}
	return nil
}

// PlantaDesconocida indica que la planta a la que se quiere asociar un recurso no existe (422).
func PlantaDesconocida(mensaje string) *Error {
	return &Error{Categoria: ErrPlantaDesconocida, Mensaje: mensaje}
}
