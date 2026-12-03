package api

import (
	"net/http"
	"time"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/services"
)

// activoAltaDTO es el esquema ActivoAlta del contrato. Los punteros distinguen un campo
// ausente de uno con valor cero.
type activoAltaDTO struct {
	ID                 string   `json:"id"`
	PlantaID           string   `json:"plantaId"`
	Tipo               string   `json:"tipo"`
	Estado             *string  `json:"estado"`
	CapacidadNominalKw *float64 `json:"capacidadNominalKw"`
	FechaInstalacion   *string  `json:"fechaInstalacion"`
}

// manejarCrearActivo atiende POST /activos (HU-INV-03): registra un activo en una planta
// existente y responde 201 con el activo creado y su ruta en Location.
func manejarCrearActivo(altas *services.Altas) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var dto activoAltaDTO
		if err := LeerJSON(w, r, &dto); err != nil {
			ResponderError(w, r, err)
			return
		}
		if dto.CapacidadNominalKw == nil {
			ResponderError(w, r, domain.Invalido("capacidadNominalKw es obligatorio.",
				domain.Detalle{Campo: "capacidadNominalKw", Problema: "es obligatorio"}))
			return
		}
		nuevo := domain.ActivoNuevo{
			ID: dto.ID, PlantaID: dto.PlantaID, Tipo: dto.Tipo, CapacidadNominalKw: *dto.CapacidadNominalKw,
		}
		if dto.Estado != nil {
			if *dto.Estado == "" {
				ResponderError(w, r, domain.Invalido("estado no puede estar vacío.",
					domain.Detalle{Campo: "estado", Problema: "debe ser operativo, en_mantenimiento o fuera_de_servicio"}))
				return
			}
			nuevo.Estado = *dto.Estado
		}
		if dto.FechaInstalacion != nil {
			fecha, err := time.Parse(time.DateOnly, *dto.FechaInstalacion)
			if err != nil {
				ResponderError(w, r, domain.Invalido("fechaInstalacion debe ser una fecha AAAA-MM-DD.",
					domain.Detalle{Campo: "fechaInstalacion", Problema: "no es una fecha válida"}))
				return
			}
			nuevo.FechaInstalacion = &fecha
		}

		activo, err := altas.RegistrarActivo(r.Context(), nuevo)
		if err != nil {
			ResponderError(w, r, err)
			return
		}
		w.Header().Set("Location", "/activos/"+activo.ID)
		EscribirJSON(w, http.StatusCreated, nuevoActivoDTO(activo))
	}
}

// plantaAltaDTO es el esquema PlantaAlta del contrato.
type plantaAltaDTO struct {
	ID                   string   `json:"id"`
	Nombre               string   `json:"nombre"`
	Tipo                 string   `json:"tipo"`
	ClienteID            string   `json:"clienteId"`
	Municipio            *string  `json:"municipio"`
	CapacidadInstaladaKw *float64 `json:"capacidadInstaladaKw"`
}

// manejarCrearPlanta atiende POST /plantas (HU-INV-03): registra una planta y responde 201 con
// la planta creada y su ruta en Location.
func manejarCrearPlanta(altas *services.Altas) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var dto plantaAltaDTO
		if err := LeerJSON(w, r, &dto); err != nil {
			ResponderError(w, r, err)
			return
		}
		planta, err := altas.RegistrarPlanta(r.Context(), domain.PlantaNueva{
			ID: dto.ID, Nombre: dto.Nombre, Tipo: dto.Tipo, ClienteID: dto.ClienteID,
			Municipio: dto.Municipio, CapacidadInstaladaKw: dto.CapacidadInstaladaKw,
		})
		if err != nil {
			ResponderError(w, r, err)
			return
		}
		w.Header().Set("Location", "/plantas/"+planta.ID)
		EscribirJSON(w, http.StatusCreated, nuevaPlantaDTO(planta))
	}
}
