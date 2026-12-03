package domain

import (
	"slices"
	"time"
	"unicode/utf8"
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

// Longitud máxima de nombre y municipio de una planta (contrato, PlantaAlta).
const MaxTextoPlanta = 120

// PlantaNueva es una planta por registrar (esquema PlantaAlta del contrato). El servidor asigna
// CreadoEn al guardarla.
type PlantaNueva struct {
	ID                   string
	Nombre               string
	Tipo                 string
	ClienteID            string
	Municipio            *string  // opcional
	CapacidadInstaladaKw *float64 // opcional: sin activos todavía, la suma de sus activos es 0
}

// ValidarPlantaNueva comprueba la planta contra el contrato.
func ValidarPlantaNueva(p PlantaNueva) error {
	var detalles []Detalle
	if !IdentificadorValido(p.ID) {
		detalles = append(detalles, Detalle{Campo: "id", Problema: "no cumple el formato de identificador"})
	}
	if n := utf8.RuneCountInString(p.Nombre); n == 0 || n > MaxTextoPlanta {
		detalles = append(detalles, Detalle{Campo: "nombre", Problema: "debe tener entre 1 y 120 caracteres"})
	}
	if !slices.Contains(TiposPlanta, p.Tipo) {
		detalles = append(detalles, Detalle{Campo: "tipo", Problema: "debe ser solar, eolica o hibrida"})
	}
	if !IdentificadorValido(p.ClienteID) {
		detalles = append(detalles, Detalle{Campo: "clienteId", Problema: "no cumple el formato de identificador"})
	}
	if p.Municipio != nil && utf8.RuneCountInString(*p.Municipio) > MaxTextoPlanta {
		detalles = append(detalles, Detalle{Campo: "municipio", Problema: "admite como máximo 120 caracteres"})
	}
	if c := p.CapacidadInstaladaKw; c != nil && !(*c >= 0) {
		detalles = append(detalles, Detalle{Campo: "capacidadInstaladaKw", Problema: "debe ser mayor o igual que 0"})
	}
	if len(detalles) > 0 {
		return Invalido("La planta no es válida.", detalles...)
	}
	return nil
}
