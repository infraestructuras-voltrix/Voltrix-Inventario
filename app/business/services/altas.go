package services

import (
	"context"
	"errors"
	"time"

	"voltrix/inventario/app/business/domain"
)

// Altas es el caso de uso de registro de recursos del catálogo (HU-INV-03): plantas y activos
// en una planta existente.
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

// RegistrarPlanta valida la planta, le asigna la marca creadoEn y la guarda. Sin capacidad
// declarada queda en 0: una planta recién registrada aún no tiene activos de generación.
// Responde Duplicado (409) si el id ya existe.
func (a *Altas) RegistrarPlanta(ctx context.Context, nueva domain.PlantaNueva) (domain.Planta, error) {
	if err := domain.ValidarPlantaNueva(nueva); err != nil {
		return domain.Planta{}, err
	}
	ctx, cancel := context.WithTimeout(ctx, EsperaConsulta)
	defer cancel()

	planta := domain.Planta{
		ID:        nueva.ID,
		Nombre:    nueva.Nombre,
		Tipo:      nueva.Tipo,
		ClienteID: nueva.ClienteID,
		Municipio: nueva.Municipio,
		CreadoEn:  a.ahora().UTC().Truncate(time.Microsecond),
	}
	if nueva.CapacidadInstaladaKw != nil {
		planta.CapacidadInstaladaKw = *nueva.CapacidadInstaladaKw
	}
	guardada, err := a.repositorio.InsertarPlanta(ctx, planta, nueva.CapacidadInstaladaKw != nil)
	if errors.Is(err, domain.ErrDuplicado) {
		return domain.Planta{}, &domain.Error{Categoria: domain.ErrDuplicado,
			Mensaje: "Ya existe una planta con el identificador " + nueva.ID + ".", Causa: err}
	}
	return guardada, err
}
