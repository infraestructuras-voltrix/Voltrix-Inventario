package infrastructure

import (
	"context"
	"database/sql"
	"errors"
	"time"

	"github.com/lib/pq"

	"voltrix/inventario/app/business/domain"
)

// Lotes implementa el acceso a datos para las operaciones por lote.
type Lotes struct {
	DB *sql.DB
}

// Una sola consulta para todo el lote (hasta 200 ids): ids viaja como un arreglo text[]
// parametrizado y usa el índice de la llave primaria.
const sqlBuscarActivos = `SELECT id, planta_id, tipo, estado, capacidad_nominal_kw, fecha_instalacion, actualizado_en
	FROM activos WHERE id = ANY($1)`

// BuscarActivos devuelve los activos que existen entre ids, en cualquier orden. Los que no
// existen no vienen: el servicio los reporta como desconocidos.
func (l Lotes) BuscarActivos(ctx context.Context, ids []string) ([]domain.Activo, error) {
	filas, err := l.DB.QueryContext(ctx, sqlBuscarActivos, pq.Array(ids))
	if err != nil {
		return nil, traducirError(err)
	}
	defer filas.Close()
	activos := make([]domain.Activo, 0, len(ids))
	for filas.Next() {
		activo, err := leerActivo(filas)
		if err != nil {
			return nil, traducirError(err)
		}
		activos = append(activos, activo)
	}
	return activos, traducirError(filas.Err())
}

// AplicarCambio bloquea la fila mientras compara y guarda su estado. Así los lotes
// concurrentes de distintas réplicas deciden sobre el último estado confirmado.
func (l Lotes) AplicarCambio(ctx context.Context, cambio domain.Cambio) (domain.ResultadoCambio, error) {
	tx, err := l.DB.BeginTx(ctx, nil)
	if err != nil {
		return domain.ResultadoCambio{}, traducirError(err)
	}
	defer tx.Rollback()

	var vigente domain.EstadoVigente
	err = tx.QueryRowContext(ctx,
		"SELECT estado, actualizado_en FROM activos WHERE id = $1 FOR UPDATE", cambio.ID,
	).Scan(&vigente.Estado, &vigente.ActualizadoEn)
	if errors.Is(err, sql.ErrNoRows) {
		return domain.ResultadoCambio{ID: cambio.ID, Resultado: domain.ResultadoDesconocido}, nil
	}
	if err != nil {
		return domain.ResultadoCambio{}, traducirError(err)
	}

	// PostgreSQL almacena microsegundos. Comparar y guardar con la misma precisión
	// conserva la idempotencia incluso si el evento trae más decimales.
	cambio.ActualizadoEn = cambio.ActualizadoEn.UTC().Truncate(time.Microsecond)
	resultado := domain.Decidir(vigente, cambio)
	if resultado == domain.ResultadoActualizado {
		_, err = tx.ExecContext(ctx, "UPDATE activos SET estado = $2, actualizado_en = $3 WHERE id = $1",
			cambio.ID, cambio.Estado, cambio.ActualizadoEn)
		if err != nil {
			return domain.ResultadoCambio{}, traducirError(err)
		}
		vigente = domain.EstadoVigente{Estado: cambio.Estado, ActualizadoEn: cambio.ActualizadoEn}
	}
	if err := tx.Commit(); err != nil {
		return domain.ResultadoCambio{}, traducirError(err)
	}
	return domain.ResultadoCambio{
		ID: cambio.ID, Resultado: resultado, EstadoVigente: vigente.Estado, ActualizadoEn: &vigente.ActualizadoEn,
	}, nil
}
