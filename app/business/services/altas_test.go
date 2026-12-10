package services

import (
	"context"
	"errors"
	"testing"
	"time"

	"voltrix/inventario/app/business/domain"
)

// repositorioAltasFalso es un doble de prueba del puerto RepositorioAltas.
type repositorioAltasFalso struct {
	err       error
	insertado *domain.Activo
	planta    *domain.Planta
}

func (r *repositorioAltasFalso) InsertarPlanta(_ context.Context, p domain.Planta, _ bool) (domain.Planta, error) {
	if r.err != nil {
		return domain.Planta{}, r.err
	}
	r.planta = &p
	return p, nil
}

func (r *repositorioAltasFalso) InsertarActivo(_ context.Context, a domain.Activo) (domain.Activo, error) {
	if r.err != nil {
		return domain.Activo{}, r.err
	}
	r.insertado = &a
	return a, nil
}

var panelNuevo = domain.ActivoNuevo{ID: "PL-001-PS-90", PlantaID: "PL-001", Tipo: "panel_solar", CapacidadNominalKw: 0.55}

func TestRegistrarActivoAsignaEstadoYMarca(t *testing.T) {
	repo := &repositorioAltasFalso{}
	altas := NuevasAltas(repo)
	ahora := time.Date(2026, 12, 3, 10, 0, 0, 123456789, time.FixedZone("COT", -5*3600))
	altas.ahora = func() time.Time { return ahora }

	activo, err := altas.RegistrarActivo(context.Background(), panelNuevo)
	if err != nil {
		t.Fatal(err)
	}
	quiero := time.Date(2026, 12, 3, 15, 0, 0, 123456000, time.UTC)
	if activo.Estado != "operativo" || !activo.ActualizadoEn.Equal(quiero) || activo.ActualizadoEn.Location() != time.UTC {
		t.Fatalf("activo = %+v", activo)
	}
	if repo.insertado == nil || repo.insertado.PlantaID != "PL-001" || repo.insertado.Tipo != "panel_solar" {
		t.Fatalf("insertado = %+v", repo.insertado)
	}
}

func TestRegistrarActivoInvalidoNoVaALaBase(t *testing.T) {
	repo := &repositorioAltasFalso{}
	invalido := panelNuevo
	invalido.CapacidadNominalKw = 0
	if _, err := NuevasAltas(repo).RegistrarActivo(context.Background(), invalido); !errors.Is(err, domain.ErrSolicitudInvalida) {
		t.Fatalf("err = %v, quiero solicitud inválida", err)
	}
	if repo.insertado != nil {
		t.Fatal("no debía insertar un activo inválido")
	}
}

func TestRegistrarActivoTraduceErroresDelRepositorio(t *testing.T) {
	casos := []struct {
		err     error
		quiero  error
		mensaje string
	}{
		{&domain.Error{Categoria: domain.ErrDuplicado}, domain.ErrDuplicado, "Ya existe un activo con el identificador PL-001-PS-90."},
		{&domain.Error{Categoria: domain.ErrPlantaDesconocida}, domain.ErrPlantaDesconocida, "La planta PL-001 no está registrada."},
	}
	for _, c := range casos {
		_, err := NuevasAltas(&repositorioAltasFalso{err: c.err}).RegistrarActivo(context.Background(), panelNuevo)
		var e *domain.Error
		if !errors.Is(err, c.quiero) || !errors.As(err, &e) || e.Mensaje != c.mensaje {
			t.Errorf("err = %v, quiero %v con mensaje %q", err, c.quiero, c.mensaje)
		}
	}

	caida := domain.NoDisponible(errors.New("conexión rechazada"))
	if _, err := NuevasAltas(&repositorioAltasFalso{err: caida}).RegistrarActivo(context.Background(), panelNuevo); !errors.Is(err, domain.ErrNoDisponible) {
		t.Fatalf("base caída: err = %v, quiero no disponible", err)
	}
}

func TestRegistrarPlanta(t *testing.T) {
	repo := &repositorioAltasFalso{}
	altas := NuevasAltas(repo)
	altas.ahora = func() time.Time { return time.Date(2026, 12, 3, 10, 0, 0, 123456789, time.FixedZone("COT", -5*3600)) }

	planta, err := altas.RegistrarPlanta(context.Background(),
		domain.PlantaNueva{ID: "PL-090", Nombre: "Parque Eólico", Tipo: "eolica", ClienteID: "CLI-02"})
	if err != nil {
		t.Fatal(err)
	}
	quiero := time.Date(2026, 12, 3, 15, 0, 0, 123456000, time.UTC)
	if !planta.CreadoEn.Equal(quiero) || planta.CreadoEn.Location() != time.UTC || planta.CapacidadInstaladaKw != 0 || repo.planta == nil {
		t.Fatalf("planta = %+v", planta)
	}

	if _, err := NuevasAltas(&repositorioAltasFalso{}).RegistrarPlanta(context.Background(),
		domain.PlantaNueva{ID: "PL-090", Tipo: "eolica", ClienteID: "CLI-02"}); !errors.Is(err, domain.ErrSolicitudInvalida) {
		t.Fatalf("sin nombre: err = %v", err)
	}

	_, err = NuevasAltas(&repositorioAltasFalso{err: &domain.Error{Categoria: domain.ErrDuplicado}}).RegistrarPlanta(
		context.Background(), domain.PlantaNueva{ID: "PL-001", Nombre: "X", Tipo: "solar", ClienteID: "CLI-01"})
	var e *domain.Error
	if !errors.Is(err, domain.ErrDuplicado) || !errors.As(err, &e) || e.Mensaje != "Ya existe una planta con el identificador PL-001." {
		t.Fatalf("duplicada: err = %v", err)
	}
}
