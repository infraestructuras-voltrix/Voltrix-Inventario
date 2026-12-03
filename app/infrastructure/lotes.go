package infrastructure

import (
	"context"
	"database/sql"
	"errors"
	"time"

	"voltrix/inventario/app/business/domain"
)

// Lotes implementa el acceso a datos para las operaciones por lote.
type Lotes struct {
	DB *sql.DB
}

// BuscarActivos devuelve los activos que existen entre ids, en cualquier orden.
func (l Lotes) BuscarActivos(_ context.Context, _ []string) ([]domain.Activo, error) {
	return nil, errors.New("consulta de lotes no implementada")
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
