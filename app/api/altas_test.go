package api

import (
	"context"
	"net/http"
	"strings"
	"testing"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/services"
)

// altasFalsas es un doble del puerto RepositorioAltas.
type altasFalsas struct {
	err       error
	insertado *domain.Activo
	planta    *domain.Planta
}

func (a *altasFalsas) InsertarActivo(_ context.Context, activo domain.Activo) (domain.Activo, error) {
	if a.err != nil {
		return domain.Activo{}, a.err
	}
	a.insertado = &activo
	return activo, nil
}

func (a *altasFalsas) InsertarPlanta(_ context.Context, planta domain.Planta, _ bool) (domain.Planta, error) {
	if a.err != nil {
		return domain.Planta{}, a.err
	}
	a.planta = &planta
	return planta, nil
}

func servidorConAltas(t *testing.T, repo *altasFalsas) http.Handler {
	t.Helper()
	h, err := Nuevo(Dependencias{
		Salud:           services.NuevaSalud(baseFalsa{}),
		Catalogo:        services.NuevoCatalogo(&catalogoFalso{}),
		Altas:           services.NuevasAltas(repo),
		Contrato:        contrato(t),
		Version:         "prueba",
		MaxConcurrentes: 2,
		Log:             logSilencioso,
	})
	if err != nil {
		t.Fatal(err)
	}
	return h
}

func TestCrearActivo(t *testing.T) {
	repo := &altasFalsas{}
	w := pedir(servidorConAltas(t, repo), "POST", "/activos",
		`{"id":"PL-001-PS-90","plantaId":"PL-001","tipo":"panel_solar","capacidadNominalKw":0.55,"fechaInstalacion":"2025-03-14"}`)
	if w.Code != http.StatusCreated || w.Header().Get("Location") != "/activos/PL-001-PS-90" ||
		w.Header().Get("X-Inventario-Demo") != "" {
		t.Fatalf("HTTP %d Location=%q %s", w.Code, w.Header().Get("Location"), w.Body)
	}
	cuerpo := decodificar[map[string]any](t, w)
	if cuerpo["estado"] != "operativo" || cuerpo["fechaInstalacion"] != "2025-03-14" || cuerpo["actualizadoEn"] == "" {
		t.Fatalf("cuerpo = %v", cuerpo)
	}
	if repo.insertado == nil || repo.insertado.FechaInstalacion == nil {
		t.Fatalf("insertado = %+v", repo.insertado)
	}
}

func TestCrearActivoSolicitudInvalida(t *testing.T) {
	for nombre, cuerpo := range map[string]string{
		"sin capacidad":    `{"id":"PL-001-PS-90","plantaId":"PL-001","tipo":"panel_solar"}`,
		"capacidad cero":   `{"id":"PL-001-PS-90","plantaId":"PL-001","tipo":"panel_solar","capacidadNominalKw":0}`,
		"tipo desconocido": `{"id":"PL-001-PS-90","plantaId":"PL-001","tipo":"inversor","capacidadNominalKw":1}`,
		"estado vacío":     `{"id":"PL-001-PS-90","plantaId":"PL-001","tipo":"turbina","estado":"","capacidadNominalKw":1}`,
		"fecha inválida":   `{"id":"PL-001-PS-90","plantaId":"PL-001","tipo":"turbina","capacidadNominalKw":1,"fechaInstalacion":"14/03/2025"}`,
		"campo extra":      `{"id":"PL-001-PS-90","plantaId":"PL-001","tipo":"turbina","capacidadNominalKw":1,"color":"rojo"}`,
		"mayúsculas":       `{"id":"PL-001-PS-90","plantaId":"PL-001","tipo":"turbina","capacidadNominalKw":1,"Estado":"operativo"}`,
		"fecha nula":       `{"id":"PL-001-PS-90","plantaId":"PL-001","tipo":"turbina","capacidadNominalKw":1,"fechaInstalacion":null}`,
		"sin id":           `{"plantaId":"PL-001","tipo":"turbina","capacidadNominalKw":1}`,
	} {
		repo := &altasFalsas{}
		w := pedir(servidorConAltas(t, repo), "POST", "/activos", cuerpo)
		if c := decodificar[cuerpoError](t, w); w.Code != http.StatusBadRequest || c.Codigo != "SOLICITUD_INVALIDA" || len(c.Detalles) == 0 {
			t.Errorf("%s: HTTP %d %+v", nombre, w.Code, c)
		}
		if repo.insertado != nil {
			t.Errorf("%s: no debía insertar", nombre)
		}
	}
}

func TestCrearActivoErroresDelRepositorio(t *testing.T) {
	casos := []struct {
		err    error
		status int
		codigo string
	}{
		{&domain.Error{Categoria: domain.ErrDuplicado}, http.StatusConflict, "DUPLICADO"},
		{&domain.Error{Categoria: domain.ErrPlantaDesconocida}, http.StatusUnprocessableEntity, "PLANTA_DESCONOCIDA"},
	}
	for _, c := range casos {
		w := pedir(servidorConAltas(t, &altasFalsas{err: c.err}), "POST", "/activos",
			`{"id":"PL-001-PS-90","plantaId":"PL-999","tipo":"panel_solar","capacidadNominalKw":0.55}`)
		if cuerpo := decodificar[cuerpoError](t, w); w.Code != c.status || cuerpo.Codigo != c.codigo || cuerpo.Mensaje == "" {
			t.Errorf("%v: HTTP %d %+v", c.err, w.Code, cuerpo)
		}
	}
}

func TestCrearPlanta(t *testing.T) {
	repo := &altasFalsas{}
	w := pedir(servidorConAltas(t, repo), "POST", "/plantas",
		`{"id":"PL-090","nombre":"Microplanta Solar Jamundí","tipo":"solar","clienteId":"CLI-COOP-01","municipio":"Jamundí","capacidadInstaladaKw":120.5}`)
	if w.Code != http.StatusCreated || w.Header().Get("Location") != "/plantas/PL-090" ||
		w.Header().Get("X-Inventario-Demo") != "" {
		t.Fatalf("HTTP %d Location=%q %s", w.Code, w.Header().Get("Location"), w.Body)
	}
	cuerpo := decodificar[map[string]any](t, w)
	if cuerpo["municipio"] != "Jamundí" || cuerpo["capacidadInstaladaKw"] != 120.5 || cuerpo["creadoEn"] == "" {
		t.Fatalf("cuerpo = %v", cuerpo)
	}

	// Sin municipio ni capacidad: la planta nace sin activos, con capacidad 0.
	w = pedir(servidorConAltas(t, repo), "POST", "/plantas",
		`{"id":"PL-091","nombre":"Parque Eólico","tipo":"eolica","clienteId":"CLI-02"}`)
	if w.Code != http.StatusCreated || repo.planta == nil || repo.planta.Municipio != nil || repo.planta.CapacidadInstaladaKw != 0 {
		t.Fatalf("HTTP %d insertada = %+v", w.Code, repo.planta)
	}
}

func TestCrearPlantaSolicitudInvalida(t *testing.T) {
	for nombre, cuerpo := range map[string]string{
		"sin nombre":         `{"id":"PL-090","tipo":"solar","clienteId":"CLI-01"}`,
		"tipo desconocido":   `{"id":"PL-090","nombre":"X","tipo":"nuclear","clienteId":"CLI-01"}`,
		"cliente inválido":   `{"id":"PL-090","nombre":"X","tipo":"solar","clienteId":"CLI 01"}`,
		"capacidad negativa": `{"id":"PL-090","nombre":"X","tipo":"solar","clienteId":"CLI-01","capacidadInstaladaKw":-1}`,
		"campo extra":        `{"id":"PL-090","nombre":"X","tipo":"solar","clienteId":"CLI-01","color":"rojo"}`,
		"id inválido":        `{"id":"PL 090","nombre":"X","tipo":"solar","clienteId":"CLI-01"}`,
		"JSON incompleto":    `{"id":`,
		"cuerpo nulo":        `null`,
		"cuerpo mayor a 64 KiB": `{"id":"PL-090","nombre":"X","tipo":"solar","clienteId":"CLI-01"}` +
			strings.Repeat(" ", TamanoMaximoCuerpo),
	} {
		repo := &altasFalsas{}
		w := pedir(servidorConAltas(t, repo), "POST", "/plantas", cuerpo)
		if c := decodificar[cuerpoError](t, w); w.Code != http.StatusBadRequest || c.Codigo != "SOLICITUD_INVALIDA" || len(c.Detalles) == 0 {
			t.Errorf("%s: HTTP %d %+v", nombre, w.Code, c)
		}
		if repo.planta != nil {
			t.Errorf("%s: no debía insertar", nombre)
		}
	}
}

func TestCrearPlantaDuplicada(t *testing.T) {
	w := pedir(servidorConAltas(t, &altasFalsas{err: &domain.Error{Categoria: domain.ErrDuplicado}}), "POST", "/plantas",
		`{"id":"PL-001","nombre":"X","tipo":"solar","clienteId":"CLI-01"}`)
	if c := decodificar[cuerpoError](t, w); w.Code != http.StatusConflict || c.Codigo != "DUPLICADO" || c.Mensaje == "" {
		t.Fatalf("HTTP %d %+v", w.Code, c)
	}
}
