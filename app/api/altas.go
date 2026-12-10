package api

import (
	"encoding/json"
	"net/http"
	"slices"
	"strings"
	"time"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/services"
)

// leerCamposAlta aplica los nombres exactos del contrato y distingue un campo omitido de null.
func leerCamposAlta(w http.ResponseWriter, r *http.Request, destinos map[string]any) error {
	var campos map[string]json.RawMessage
	if err := LeerJSON(w, r, &campos); err != nil {
		return err
	}
	if campos == nil {
		return errorCuerpoJSON(nil, "El cuerpo debe ser un objeto JSON.")
	}
	var detalles []domain.Detalle
	for campo, valor := range campos {
		destino, existe := destinos[campo]
		switch {
		case !existe:
			detalles = append(detalles, domain.Detalle{Campo: campo, Problema: "campo no definido en el contrato"})
		case string(valor) == "null":
			detalles = append(detalles, domain.Detalle{Campo: campo, Problema: "no admite null"})
		case json.Unmarshal(valor, destino) != nil:
			detalles = append(detalles, domain.Detalle{Campo: campo, Problema: "valor de tipo inválido"})
		}
	}
	if len(detalles) > 0 {
		slices.SortFunc(detalles, func(a, b domain.Detalle) int { return strings.Compare(a.Campo, b.Campo) })
		return domain.Invalido("El cuerpo contiene campos inválidos.", detalles...)
	}
	return nil
}

// manejarCrearActivo atiende POST /activos (HU-INV-03): registra un activo en una planta
// existente y responde 201 con el activo creado y su ruta en Location.
func manejarCrearActivo(altas *services.Altas) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var nuevo domain.ActivoNuevo
		var estado, fechaInstalacion *string
		var capacidad *float64
		if err := leerCamposAlta(w, r, map[string]any{
			"id": &nuevo.ID, "plantaId": &nuevo.PlantaID, "tipo": &nuevo.Tipo,
			"estado": &estado, "capacidadNominalKw": &capacidad, "fechaInstalacion": &fechaInstalacion,
		}); err != nil {
			ResponderError(w, r, err)
			return
		}
		if capacidad == nil {
			ResponderError(w, r, domain.Invalido("capacidadNominalKw es obligatorio.",
				domain.Detalle{Campo: "capacidadNominalKw", Problema: "es obligatorio"}))
			return
		}
		nuevo.CapacidadNominalKw = *capacidad
		if estado != nil {
			if *estado == "" {
				ResponderError(w, r, domain.Invalido("estado no puede estar vacío.",
					domain.Detalle{Campo: "estado", Problema: "debe ser operativo, en_mantenimiento o fuera_de_servicio"}))
				return
			}
			nuevo.Estado = *estado
		}
		if fechaInstalacion != nil {
			fecha, err := time.Parse(time.DateOnly, *fechaInstalacion)
			if err != nil || fecha.Format(time.DateOnly) != *fechaInstalacion {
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

// manejarCrearPlanta atiende POST /plantas (HU-INV-03): registra una planta y responde 201 con
// la planta creada y su ruta en Location.
func manejarCrearPlanta(altas *services.Altas) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var nueva domain.PlantaNueva
		if err := leerCamposAlta(w, r, map[string]any{
			"id": &nueva.ID, "nombre": &nueva.Nombre, "tipo": &nueva.Tipo, "clienteId": &nueva.ClienteID,
			"municipio": &nueva.Municipio, "capacidadInstaladaKw": &nueva.CapacidadInstaladaKw,
		}); err != nil {
			ResponderError(w, r, err)
			return
		}
		planta, err := altas.RegistrarPlanta(r.Context(), nueva)
		if err != nil {
			ResponderError(w, r, err)
			return
		}
		w.Header().Set("Location", "/plantas/"+planta.ID)
		EscribirJSON(w, http.StatusCreated, nuevaPlantaDTO(planta))
	}
}
