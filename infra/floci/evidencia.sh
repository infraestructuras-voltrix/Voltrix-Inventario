#!/usr/bin/env bash
# Imprime en Markdown la evidencia del clúster para la entrega:
#   infra/floci/evidencia.sh > infra/floci/EVIDENCIA.md
# Si la API está desplegada (infra/floci/desplegar-app.sh), agrega sus pods, el Service con sus
# endpoints, el ConfigMap y el Secret (sin valores) que llegan por envFrom, el PVC de PostgreSQL,
# una consulta por port-forward y el reparto entre réplicas. La escritura por una réplica y la
# lectura por la otra, y el borrado de un pod, están en la demo de la HU-INV-08:
#   python -m scripts.demo.criterios --hu 08 --floci --solo 5,6
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR/entorno.sh"

seccion() {
  echo
  echo "## $1"
  echo
  echo '```'
  shift
  "$@"
  echo '```'
}

echo "# Evidencia Floci EKS · $(date --iso-8601=seconds)"
seccion "Floci" docker compose -f "$DIR/compose.yaml" ps --format 'table {{.Name}}\t{{.Image}}\t{{.Status}}'
seccion "Clúster (aws eks describe-cluster)" aws eks describe-cluster --name "$CLUSTER" \
  --query 'cluster.{nombre:name,estado:status,version:version,endpoint:endpoint,rol:roleArn,subredes:resourcesVpcConfig.subnetIds}' \
  --output table
seccion "Rol del clúster: políticas adjuntas" aws iam list-attached-role-policies --role-name "$CLUSTER-cluster" --output table
seccion "Usuario de despliegue: política en línea" aws iam get-user-policy --user-name "$CLUSTER-despliegue" \
  --policy-name eks-describe-inventario --query 'PolicyDocument' --output json
seccion "kubectl get nodes (contexto $(kubectl config current-context))" kubectl get nodes -o wide
seccion "kubectl get pods -A" kubectl get pods -A

# --- API de Inventario (T-INV-07) -----------------------------------------------------------
NAMESPACE=inventario
SELECTOR_API=app.kubernetes.io/name=inventario,app.kubernetes.io/component=api
kubectl get namespace "$NAMESPACE" >/dev/null 2>&1 || exit 0

servicio_y_endpoints() {
  kubectl get svc -n "$NAMESPACE" -o wide
  echo
  kubectl get endpointslices -n "$NAMESPACE" -l kubernetes.io/service-name=inventario -o wide
}

# Configuración por ConfigMap y credenciales por Secret. Del Secret solo se muestran las claves
# y su tamaño (kubectl describe), nunca los valores.
configuracion_y_secreto() {
  kubectl get configmap,secret -n "$NAMESPACE"
  echo
  echo "\$ kubectl get deployment inventario -o jsonpath='{.spec.template.spec.containers[?(@.name==\"api\")].envFrom}'"
  kubectl get deployment inventario -n "$NAMESPACE" \
    -o jsonpath='{.spec.template.spec.containers[?(@.name=="api")].envFrom}'
  echo
  echo
  echo "\$ kubectl get configmap inventario-config -o jsonpath='{.data}'"
  kubectl get configmap inventario-config -n "$NAMESPACE" -o jsonpath='{.data}'
  echo
  echo
  echo "\$ kubectl describe secret inventario-db   (solo claves y tamaños)"
  kubectl describe secret inventario-db -n "$NAMESPACE" | sed -n '/^Data/,$p'
}

# Consulta la API por un port-forward al Service; kubectl elige un puerto local libre.
consultar_api() {
  local registro pf puerto=""
  registro="$(mktemp)"
  kubectl port-forward -n "$NAMESPACE" svc/inventario :8080 >"$registro" 2>&1 &
  pf=$!
  for _ in $(seq 1 20); do
    puerto="$(sed -n 's/^Forwarding from 127\.0\.0\.1:\([0-9]*\) .*/\1/p' "$registro")"
    [[ -n "$puerto" ]] && break
    sleep 0.5
  done
  if [[ -n "$puerto" ]]; then
    echo "\$ kubectl port-forward -n $NAMESPACE svc/inventario $puerto:8080"
    for ruta in /health '/activos?limit=1'; do
      echo "\$ curl http://localhost:$puerto$ruta"
      curl -sS -m 5 -w '\nHTTP %{http_code}\n' "http://localhost:$puerto$ruta" || true
    done
  else
    echo "No se pudo abrir el port-forward:"
    cat "$registro"
  fi
  kill "$pf" 2>/dev/null || true
  wait "$pf" 2>/dev/null || true
  rm -f "$registro"
}

# 20 peticiones desde un pod temporal dentro del clúster (un port-forward se pega a un solo
# pod) y cuántas registró cada réplica en su log JSON. Cada petición lleva un X-Request-Id en
# formato UUID con un prefijo propio de esta corrida: la API conserva un X-Request-Id válido,
# así que el prefijo permite contar en los logs solo estas peticiones. X-Equipo-Consumidor es
# equipo-1 (nosotros), porque la API solo acepta equipo-1 a equipo-7.
reparto_entre_replicas() {
  local corrida
  corrida="$(printf '%08x' "$(date +%s)")-0000-4000-8000"
  echo "\$ kubectl run (curlimages/curl) → 20 × GET http://inventario.$NAMESPACE.svc:8080/activos?limit=1"
  kubectl run "reparto-$(date +%s)" -n "$NAMESPACE" --rm -i -q --restart=Never \
    --image=curlimages/curl:8.11.1 --command -- sh -c \
    "for i in \$(seq 1 20); do curl -s -o /dev/null -w '%{http_code} ' -H 'X-Equipo-Consumidor: equipo-1' -H \"X-Request-Id: $corrida-\$(printf '%012x' \$i)\" 'http://inventario.$NAMESPACE.svc:8080/activos?limit=1'; done; echo" || true
  echo
  echo "\$ kubectl logs -l $SELECTOR_API --prefix | grep '\"msg\":\"petición\"' | grep $corrida  (peticiones por réplica)"
  sleep 1
  { kubectl logs -n "$NAMESPACE" -l "$SELECTOR_API" -c api --prefix --tail=-1 |
    grep '"msg":"petición"' | grep "\"requestId\":\"$corrida-" || true; } |
    awk '{print $1}' | sort | uniq -c
}

seccion "Inventario: pods (2 réplicas de la API y PostgreSQL)" kubectl get pods -n "$NAMESPACE" -o wide
seccion "Inventario: Deployment y StatefulSet" kubectl get deployments,statefulsets -n "$NAMESPACE" -o wide
seccion "Inventario: Services y endpoints de la API" servicio_y_endpoints
seccion "Inventario: imagen desplegada" kubectl get deployment inventario -n "$NAMESPACE" \
  -o jsonpath='{.spec.template.spec.containers[?(@.name=="api")].image}{"\n"}'
seccion "Inventario: ConfigMap y Secret (envFrom)" configuracion_y_secreto
seccion "Inventario: PVC de PostgreSQL (local-path)" kubectl get pvc -n "$NAMESPACE" -o wide
seccion "Inventario: consulta por port-forward" consultar_api
seccion "Inventario: reparto de peticiones entre las réplicas" reparto_entre_replicas
