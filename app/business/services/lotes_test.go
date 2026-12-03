package services

import (
	"context"
	"errors"
	"slices"
	"testing"
	"time"

	"voltrix/inventario/app/business/domain"
)

// repositorioLotesFalso es un doble de prueba del puerto RepositorioLotes.
type repositorioLotesFalso struct {
	activos   map[string]domain.Activo
	err       error
	llamadas  int
	aplicados []string
}

func (r *repositorioLotesFalso) BuscarActivos(_ context.Context, ids []string) ([]domain.Activo, error) {
	r.llamadas++
	var encontrados []domain.Activo
	for _, id := range slices.Backward(ids) { // en otro orden a propósito
		if a, ok := r.activos[id]; ok {
			encontrados = append(encontrados, a)
		}
	}
	return encontrados, r.err
}

func (r *repositorioLotesFalso) AplicarCambio(_ context.Context, c domain.Cambio) (domain.ResultadoCambio, error) {
	r.llamadas++
	r.aplicados = append(r.aplicados, c.ID)
	if r.err != nil {
		return domain.ResultadoCambio{}, r.err
	}
	if _, ok := r.activos[c.ID]; !ok {
		return domain.ResultadoCambio{ID: c.ID, Resultado: domain.ResultadoDesconocido}, nil
	}
	return domain.ResultadoCambio{ID: c.ID, Resultado: domain.ResultadoActualizado, EstadoVigente: c.Estado, ActualizadoEn: &c.ActualizadoEn}, nil
}

func repoConActivos(ids ...string) *repositorioLotesFalso {
	r := &repositorioLotesFalso{activos: map[string]domain.Activo{}}
	for _, id := range ids {
		r.activos[id] = domain.Activo{ID: id, PlantaID: id[:6]}
	}
	return r
}

func TestConsultarConservaElOrdenYSeparaDesconocidos(t *testing.T) {
	repo := repoConActivos("PL-001-PS-07", "PL-002-TB-01")
	resultado, err := NuevoLotes(repo, 4).Consultar(context.Background(), []string{"PL-001-PS-07", "PL-999-PS-01", "PL-002-TB-01"})
	if err != nil {
		t.Fatal(err)
	}
	var ids []string
	for _, a := range resultado.Encontrados {
		ids = append(ids, a.ID)
	}
	if !slices.Equal(ids, []string{"PL-001-PS-07", "PL-002-TB-01"}) || !slices.Equal(resultado.Desconocidos, []string{"PL-999-PS-01"}) {
		t.Fatalf("encontrados=%v desconocidos=%v", ids, resultado.Desconocidos)
	}
	if repo.llamadas != 1 {
		t.Fatalf("el repositorio se llamó %d veces; debe ser una sola consulta", repo.llamadas)
	}
}

func TestConsultarTodosDesconocidosDevuelveListasVacias(t *testing.T) {
	resultado, err := NuevoLotes(repoConActivos(), 4).Consultar(context.Background(), []string{"PL-999-PS-01"})
	if err != nil || resultado.Encontrados == nil || len(resultado.Encontrados) != 0 || len(resultado.Desconocidos) != 1 {
		t.Fatalf("resultado=%+v err=%v", resultado, err)
	}
}

func TestConsultarValidaAntesDeIrALaBase(t *testing.T) {
	repo := repoConActivos()
	for _, ids := range [][]string{nil, {"PL-001-PS-07", "PL-001-PS-07"}, {"no válido"}} {
		if _, err := NuevoLotes(repo, 4).Consultar(context.Background(), ids); !errors.Is(err, domain.ErrSolicitudInvalida) {
			t.Errorf("ids %v: err = %v, quiero solicitud inválida", ids, err)
		}
	}
	if repo.llamadas != 0 {
		t.Fatalf("se consultó la base %d veces con lotes inválidos", repo.llamadas)
	}
}

func TestActualizarEstadosArmaElLote(t *testing.T) {
	t0 := time.Date(2026, 11, 19, 14, 0, 0, 0, time.UTC)
	repo := repoConActivos("PL-001-PS-07")
	lote, err := NuevoLotes(repo, 4).ActualizarEstados(context.Background(), []domain.Cambio{
		{ID: "PL-001-PS-07", Estado: "en_mantenimiento", ActualizadoEn: t0},
		{ID: "PL-999-PS-01", Estado: "operativo", ActualizadoEn: t0},
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(lote.Resultados) != 2 || lote.Resultados[0].Resultado != domain.ResultadoActualizado || lote.Resultados[1].Resultado != domain.ResultadoDesconocido {
		t.Fatalf("resultados = %+v", lote.Resultados)
	}
	if lote.Resumen[domain.ResultadoActualizado] != 1 || lote.Resumen[domain.ResultadoDesconocido] != 1 || len(lote.Resumen) != len(domain.Resultados) {
		t.Fatalf("resumen = %v", lote.Resumen)
	}
	if lote.Workers != 1 || lote.DuracionMs < 0 {
		t.Fatalf("workers=%d duracionMs=%d (la línea base usa un worker)", lote.Workers, lote.DuracionMs)
	}
}

func TestActualizarEstadosLoteInvalidoNoAplicaNada(t *testing.T) {
	repo := repoConActivos("PL-001-PS-07")
	_, err := NuevoLotes(repo, 4).ActualizarEstados(context.Background(), []domain.Cambio{
		{ID: "PL-001-PS-07", Estado: "en_mantenimiento", ActualizadoEn: time.Now()},
		{ID: "PL-001-PS-08", Estado: "roto", ActualizadoEn: time.Now()},
	})
	if !errors.Is(err, domain.ErrSolicitudInvalida) || len(repo.aplicados) != 0 {
		t.Fatalf("err=%v aplicados=%v", err, repo.aplicados)
	}
}

func TestActualizarEstadosConBaseNoDisponible(t *testing.T) {
	for _, causa := range []error{
		domain.NoDisponible(errors.New("conexión rechazada")),
		context.DeadlineExceeded,
	} {
		repo := repoConActivos("PL-001-PS-07")
		repo.err = causa
		_, err := NuevoLotes(repo, 4).ActualizarEstados(context.Background(), []domain.Cambio{
			{ID: "PL-001-PS-07", Estado: "en_mantenimiento", ActualizadoEn: time.Now()},
		})
		if !errors.Is(err, domain.ErrNoDisponible) || !errors.Is(err, causa) {
			t.Errorf("error = %v, se esperaba no disponible por %v", err, causa)
		}
	}
}
