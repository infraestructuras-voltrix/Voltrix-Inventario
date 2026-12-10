# Evidencia EC2 · Inventario · 2026-12-03T12:54:49-05:00

Pila `voltrix-inventario`, región `us-east-2`, URL publicada `http://inventario-voltrix.duckdns.org:7060`.

## Pila de CloudFormation

```
actualizada: '2026-12-03T17:37:08.887000+00:00'
creada: '2026-12-03T17:25:14.369000+00:00'
estado: UPDATE_COMPLETE
parametros:
- ParameterKey: ApiPuerto
  ParameterValue: '7060'
- ParameterKey: UbuntuImage
  ParameterValue: /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id
  ResolvedValue: ami-0a4a53369c20b0ccf
- ParameterKey: ApiClientCidr
  ParameterValue: 0.0.0.0/0
- ParameterKey: IpElasticaExistente
  ParameterValue: eipalloc-07bca7881368ccaaa
- ParameterKey: SshClientCidr
  ParameterValue: 0.0.0.0/0
- ParameterKey: InstanceType
  ParameterValue: t3.micro
```

## Instancia

```
--------------------------------------------
|             DescribeInstances            |
+------------+-----------------------------+
|  estado    |  running                    |
|  imagen    |  ami-0a4a53369c20b0ccf      |
|  imdsv2    |  required                   |
|  ipPublica |  3.133.178.48               |
|  lanzada   |  2026-12-03T17:25:48+00:00  |
|  tipo      |  t3.micro                   |
|  zona      |  us-east-2a                 |
+------------+-----------------------------+
```

## Grupo de seguridad: reglas de entrada

```
----------------------------------------------
|           DescribeSecurityGroups           |
+-------+--------+-------------+-------------+
| desde | hasta  |   origen    |  protocolo  |
+-------+--------+-------------+-------------+
|  22   |  22    |  0.0.0.0/0  |  tcp        |
|  7060 |  7060  |  0.0.0.0/0  |  tcp        |
+-------+--------+-------------+-------------+
```

## El dominio publicado apunta a la IP elástica

```
IP elástica de la instancia: 3.133.178.48
inventario-voltrix.duckdns.org resuelve a: 3.133.178.48
✓ coinciden
```

## Desde fuera de AWS

```
Cliente: Linux 7.3.6-3-cachyos fuera de AWS → http://inventario-voltrix.duckdns.org:7060

$ curl -H 'X-Equipo-Consumidor: equipo-1' http://inventario-voltrix.duckdns.org:7060/health
{"estado":"disponible","baseDatos":"ok","version":"12ab43f2f66e7d1086cc25321b98acd1310c030c","tiempoActivoSeg":1286}

HTTP 200 · 0.904005 s

$ curl -H 'X-Equipo-Consumidor: equipo-1' http://inventario-voltrix.duckdns.org:7060/activos/PL-001-PS-07
{"id":"PL-001-PS-07","plantaId":"PL-001","tipo":"panel_solar","estado":"fuera_de_servicio","capacidadNominalKw":0.55,"fechaInstalacion":"2025-03-14","actualizadoEn":"2026-11-19T14:05:00Z"}

HTTP 200 · 0.500380 s

$ curl -o /dev/null http://inventario-voltrix.duckdns.org:7060/openapi.yaml
HTTP 200 · 51385 bytes

Puertos (conexión TCP desde esta máquina):
inventario-voltrix.duckdns.org:7060  abierto
inventario-voltrix.duckdns.org:22  abierto
inventario-voltrix.duckdns.org:5432  cerrado o filtrado
```

## En la EC2: swap y memoria

```
$ swapon --show; echo; free -m
NAME      TYPE  SIZE  USED PRIO
/swapfile file 1024M 23.5M   -1

               total        used        free      shared  buff/cache   available
Mem:             909         407          92          11         541         502
Swap:           1023          23        1000

```

## En la EC2: contenedores (límites de memoria y reinicio)

```
$ cd ~/voltrix-inventario && docker compose ps && echo && docker inspect --format '{{.Name}}  mem_limit={{.HostConfig.Memory}}  restart={{.HostConfig.RestartPolicy.Name}}  inicio={{.State.StartedAt}}' $(docker compose ps -q)
NAME                       IMAGE                                                                                              COMMAND                  SERVICE   CREATED          STATUS                    PORTS
voltrix-inventario-api-1   ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:12ab43f2f66e7d1086cc25321b98acd1310c030c   "/app/inventario"        api       27 minutes ago   Up 21 minutes (healthy)   0.0.0.0:7060->8080/tcp, [::]:7060->8080/tcp
voltrix-inventario-db-1    postgres:16-alpine                                                                                 "docker-entrypoint.s…"   db        27 minutes ago   Up 27 minutes (healthy)   5432/tcp

/voltrix-inventario-api-1  mem_limit=134217728  restart=unless-stopped  inicio=2026-12-03T17:33:28.6611547Z
/voltrix-inventario-db-1  mem_limit=268435456  restart=unless-stopped  inicio=2026-12-03T17:27:46.988380792Z

```

## En la EC2: docker stats --no-stream

```
$ docker stats --no-stream
CONTAINER ID   NAME                       CPU %     MEM USAGE / LIMIT   MEM %     NET I/O         BLOCK I/O        PIDS
a877ad9e7e07   voltrix-inventario-api-1   0.00%     3.926MiB / 128MiB   3.07%     271kB / 570kB   193kB / 0B       8
7aa9055033a9   voltrix-inventario-db-1    3.47%     27.94MiB / 256MiB   10.91%    103kB / 161kB   8.4MB / 58.4MB   7

```

## En la EC2: imágenes y volumen de PostgreSQL

```
$ cd ~/voltrix-inventario && docker compose images && echo && docker volume inspect voltrix-inventario_pgdata --format '{{.Name}}  creado {{.CreatedAt}}'
CONTAINER                  REPOSITORY                                                TAG                                        PLATFORM            IMAGE ID            SIZE                CREATED
voltrix-inventario-api-1   ghcr.io/infraestructuras-voltrix/voltrix-inventario-api   12ab43f2f66e7d1086cc25321b98acd1310c030c   linux/amd64         dbb2dc41eab5        7.17MB              27 minutes ago
voltrix-inventario-db-1    postgres                                                  16-alpine                                  linux/amd64         f2f98726820d        116MB               27 minutes ago

voltrix-inventario_pgdata  creado 2026-12-03T17:27:46Z

```

## En la EC2: puertos en escucha (5432 no debe aparecer)

```
$ ss -tlnH
LISTEN 0      4096      127.0.0.54:53    0.0.0.0:*
LISTEN 0      4096         0.0.0.0:7060  0.0.0.0:*
LISTEN 0      4096   127.0.0.53%lo:53    0.0.0.0:*
LISTEN 0      4096       127.0.0.1:43047 0.0.0.0:*
LISTEN 0      4096         0.0.0.0:22    0.0.0.0:*
LISTEN 0      4096            [::]:7060     [::]:*
LISTEN 0      4096            [::]:22       [::]:*

```

## En la EC2: puerto de la API en el .env (sin la contraseña)

```
$ grep ^API_PUERTO_HOST= ~/voltrix-inventario/.env
API_PUERTO_HOST=7060

```
