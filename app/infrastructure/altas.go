package infrastructure

import (
	"context"
	"database/sql"
	"errors"

	"github.com/lib/pq"

	"voltrix/inventario/app/business/domain"
)

// Código de PostgreSQL para una violación de llave foránea (la planta del activo no existe).
const violacionLlaveForanea = "23503"

// Altas registra recursos nuevos en el catálogo. Implementa services.RepositorioAltas.
type Altas struct {
	DB *sql.DB
}

const sqlInsertarActivo = `INSERT INTO activos
		(id, planta_id, tipo, estado, capacidad_nominal_kw, fecha_instalacion, actualizado_en)
	VALUES ($1, $2, $3, $4, $5, $6, $7)
	RETURNING id, planta_id, tipo, estado, capacidad_nominal_kw, fecha_instalacion, actualizado_en`

// InsertarActivo guarda el activo y lo devuelve como quedó en la base. La llave primaria
// rechaza un id repetido (Duplicado) y la llave foránea una planta inexistente
// (PlantaDesconocida), sin consultas previas que puedan quedar desactualizadas.
func (a Altas) InsertarActivo(ctx context.Context, activo domain.Activo) (domain.Activo, error) {
	var fechaInstalacion any // NULL si no se informó
	if activo.FechaInstalacion != nil {
		fechaInstalacion = activo.FechaInstalacion.Format("2006-01-02")
	}
	guardado, err := leerActivo(a.DB.QueryRowContext(ctx, sqlInsertarActivo,
		activo.ID, activo.PlantaID, activo.Tipo, activo.Estado, activo.CapacidadNominalKw,
		fechaInstalacion, activo.ActualizadoEn))

	var errPostgres *pq.Error
	if errors.As(err, &errPostgres) && errPostgres.Code == violacionLlaveForanea {
		return domain.Activo{}, &domain.Error{Categoria: domain.ErrPlantaDesconocida, Causa: err}
	}
	return guardado, traducirError(err)
}

const sqlInsertarPlanta = `INSERT INTO plantas
		(id, nombre, tipo, cliente_id, municipio, capacidad_instalada_kw, creado_en)
	VALUES ($1, $2, $3, $4, $5, $6, $7)
	RETURNING id, nombre, tipo, cliente_id, municipio, COALESCE(capacidad_instalada_kw, 0), creado_en`

// InsertarPlanta guarda la planta y la devuelve como quedó en la base. La llave primaria
// rechaza un id repetido (Duplicado).
func (a Altas) InsertarPlanta(ctx context.Context, planta domain.Planta, capacidadDeclarada bool) (domain.Planta, error) {
	var capacidad any
	if capacidadDeclarada {
		capacidad = planta.CapacidadInstaladaKw
	}
	guardada, err := leerPlanta(a.DB.QueryRowContext(ctx, sqlInsertarPlanta,
		planta.ID, planta.Nombre, planta.Tipo, planta.ClienteID, planta.Municipio,
		capacidad, planta.CreadoEn))
	return guardada, traducirError(err)
}
