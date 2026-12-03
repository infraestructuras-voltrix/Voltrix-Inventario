package services

import (
	"context"
	"errors"
	"time"

	"voltrix/inventario/app/business/domain"
)

// Altas es el caso de uso de registro de recursos del catálogo (HU-INV-03): hoy, activos en
// una planta existente. El registro de plantas (POST /plantas) se agrega aquí mismo.
type Altas struct {
	repositorio RepositorioAltas
	ahora       func() time.Time
}

// NuevasAltas crea el caso de uso sobre el repositorio dado.
func NuevasAltas(repositorio RepositorioAltas) *Altas {
	return &Altas{repositorio: repositorio, ahora: time.Now}
}

// RegistrarActivo valida el activo, le asigna la marca actualizadoEn y lo guarda. Responde
// Duplicado (409) si el id ya existe y PlantaDesconocida (422) si la planta no existe.
func (a *Altas) RegistrarActivo(ctx context.Context, nuevo domain.ActivoNuevo) (domain.Activo, error) {
	if err := domain.ValidarActivoNuevo(&nuevo); err != nil {
		return domain.Activo{}, err
	}
	ctx, cancel := context.WithTimeout(ctx, EsperaConsulta)
	defer cancel()

	activo, err := a.repositorio.InsertarActivo(ctx, domain.Activo{
		ID:                 nuevo.ID,
		PlantaID:           nuevo.PlantaID,
		Tipo:               nuevo.Tipo,
		Estado:             nuevo.Estado,
		CapacidadNominalKw: nuevo.CapacidadNominalKw,
		FechaInstalacion:   nuevo.FechaInstalacion,
		// PostgreSQL guarda microsegundos: la marca que se responde es la que queda guardada.
		ActualizadoEn: a.ahora().UTC().Truncate(time.Microsecond),
	})
	switch {
	case errors.Is(err, domain.ErrDuplicado):
		return domain.Activo{}, &domain.Error{Categoria: domain.ErrDuplicado,
			Mensaje: "Ya existe un activo con el identificador " + nuevo.ID + ".", Causa: err}
	case errors.Is(err, domain.ErrPlantaDesconocida):
		return domain.Activo{}, &domain.Error{Categoria: domain.ErrPlantaDesconocida,
			Mensaje: "La planta " + nuevo.PlantaID + " no está registrada.", Causa: err}
	}
	return activo, err
}
