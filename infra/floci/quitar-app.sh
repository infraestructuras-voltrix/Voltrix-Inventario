#!/usr/bin/env bash
# Quita la API de Inventario del clúster de Floci: borra solo el namespace inventario
# (pods, Services, Secret y el PVC con los datos de PostgreSQL). El clúster sigue en pie;
# para volver a desplegar: infra/floci/desplegar-app.sh (con una contraseña nueva y la base vacía,
# que la API vuelve a llenar con sus migraciones).
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR/entorno.sh"

kubectl delete namespace inventario --ignore-not-found --wait=true
