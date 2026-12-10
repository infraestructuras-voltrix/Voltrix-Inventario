# Evidencia Floci EKS · 2026-12-03T13:00:39-05:00

## Floci

```
NAME                    IMAGE               STATUS
voltrix-floci-floci-1   floci/floci:2.5.0   Up 3 minutes (healthy)
```

## Clúster (aws eks describe-cluster)

```
---------------------------------------------------------------------------
|                             DescribeCluster                             |
+----------+--------------------------------------------------------------+
|  endpoint|  https://localhost:6500                                      |
|  estado  |  ACTIVE                                                      |
|  nombre  |  voltrix-inventario                                          |
|  rol     |  arn:aws:iam::000000000000:role/voltrix-inventario-cluster   |
|  version |  1.33                                                        |
+----------+--------------------------------------------------------------+
||                               subredes                                ||
|+-----------------------------------------------------------------------+|
||  subnet-45d0aa17                                                      ||
||  subnet-e6c10621                                                      ||
|+-----------------------------------------------------------------------+|
```

## Rol del clúster: políticas adjuntas

```
--------------------------------------------------------------------------------
|                           ListAttachedRolePolicies                           |
+------------------------------------------------------------------------------+
||                              AttachedPolicies                              ||
|+-------------------------------------------------+--------------------------+|
||                    PolicyArn                    |       PolicyName         ||
|+-------------------------------------------------+--------------------------+|
||  arn:aws:iam::aws:policy/AmazonEKSClusterPolicy |  AmazonEKSClusterPolicy  ||
|+-------------------------------------------------+--------------------------+|
```

## Usuario de despliegue: política en línea

```
{
    "Version": "2012-10-17",
    "Statement": [
        {
            "Action": "eks:DescribeCluster",
            "Effect": "Allow",
            "Resource": "arn:aws:eks:us-east-1:000000000000:cluster/voltrix-inventario",
            "Sid": "LeerSoloEsteCluster"
        }
    ]
}
```

## kubectl get nodes (contexto floci-inventario)

```
NAME                               STATUS   ROLES                  AGE     VERSION        INTERNAL-IP   EXTERNAL-IP   OS-IMAGE           KERNEL-VERSION    CONTAINER-RUNTIME
i-e4b0f81dfda73006a.ec2.internal   Ready    control-plane,master   2m31s   v1.33.1+k3s1   10.40.1.10    <none>        K3s v1.33.1+k3s1   7.3.6-3-cachyos   containerd://2.0.5-k3s1
```

## kubectl get pods -A

```
NAMESPACE     NAME                                      READY   STATUS    RESTARTS   AGE
inventario    inventario-76694669f7-77kz4               1/1     Running   0          13s
inventario    inventario-76694669f7-t9czk               1/1     Running   0          89s
inventario    postgres-0                                1/1     Running   0          89s
kube-system   coredns-697968c856-nz5bk                  1/1     Running   0          2m25s
kube-system   local-path-provisioner-774c6665dc-kr5r9   1/1     Running   0          2m25s
kube-system   metrics-server-6f4c6675d5-88lcv           1/1     Running   0          2m25s
```

## Inventario: pods (2 réplicas de la API y PostgreSQL)

```
NAME                          READY   STATUS    RESTARTS   AGE   IP          NODE                               NOMINATED NODE   READINESS GATES
inventario-76694669f7-77kz4   1/1     Running   0          14s   10.42.0.9   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
inventario-76694669f7-t9czk   1/1     Running   0          90s   10.42.0.5   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
postgres-0                    1/1     Running   0          90s   10.42.0.8   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
```

## Inventario: Deployment y StatefulSet

```
NAME                         READY   UP-TO-DATE   AVAILABLE   AGE   CONTAINERS   IMAGES                                                                                             SELECTOR
deployment.apps/inventario   2/2     2            2           91s   api          ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:47cf254d4005f69a5c7991b95164374d6d218c92   app.kubernetes.io/component=api,app.kubernetes.io/name=inventario

NAME                        READY   AGE   CONTAINERS   IMAGES
statefulset.apps/postgres   1/1     91s   postgres     postgres:16-alpine
```

## Inventario: Services y endpoints de la API

```
NAME         TYPE        CLUSTER-IP       EXTERNAL-IP   PORT(S)    AGE   SELECTOR
inventario   ClusterIP   10.100.239.188   <none>        8080/TCP   91s   app.kubernetes.io/component=api,app.kubernetes.io/name=inventario
postgres     ClusterIP   None             <none>        5432/TCP   91s   app.kubernetes.io/name=postgres

NAME               ADDRESSTYPE   PORTS   ENDPOINTS             AGE
inventario-hdrkc   IPv4          8080    10.42.0.5,10.42.0.9   91s
```

## Inventario: imagen desplegada

```
ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:47cf254d4005f69a5c7991b95164374d6d218c92
```

## Inventario: ConfigMap y Secret (envFrom)

```
NAME                          DATA   AGE
configmap/inventario-config   11     92s
configmap/kube-root-ca.crt    1      94s

NAME                   TYPE     DATA   AGE
secret/inventario-db   Opaque   1      93s

$ kubectl get deployment inventario -o jsonpath='{.spec.template.spec.containers[?(@.name=="api")].envFrom}'
[{"configMapRef":{"name":"inventario-config"}},{"secretRef":{"name":"inventario-db"}}]

$ kubectl get configmap inventario-config -o jsonpath='{.data}'
{"ADMISION_MAX_CONCURRENTES":"32","DB_MAX_CONEXIONES":"4","LOG_NIVEL":"info","PGCONNECT_TIMEOUT":"1","PGDATABASE":"inventario","PGHOST":"postgres","PGPORT":"5432","PGSSLMODE":"disable","PGUSER":"inventario","PUERTO":"8080","WORKERS":"4"}

$ kubectl describe secret inventario-db   (solo claves y tamaños)
Data
====
PGPASSWORD:  32 bytes
```

## Inventario: PVC de PostgreSQL (local-path)

```
NAME              STATUS   VOLUME                                     CAPACITY   ACCESS MODES   STORAGECLASS   VOLUMEATTRIBUTESCLASS   AGE   VOLUMEMODE
data-postgres-0   Bound    pvc-5e2adbec-2a46-48c2-a44c-37d47982c0c3   1Gi        RWO            local-path     <unset>                 94s   Filesystem
```

## Inventario: consulta por port-forward

```
$ kubectl port-forward -n inventario svc/inventario 37203:8080
$ curl http://localhost:37203/health
{"estado":"disponible","baseDatos":"ok","version":"47cf254d4005f69a5c7991b95164374d6d218c92","tiempoActivoSeg":66}

HTTP 200
$ curl http://localhost:37203/activos?limit=1
{"datos":[{"id":"PL-001-BB-01","plantaId":"PL-001","tipo":"banco_baterias","estado":"operativo","capacidadNominalKw":30,"fechaInstalacion":"2025-03-14","actualizadoEn":"2026-11-19T13:00:00Z"}],"total":1270,"limit":1,"offset":0}

HTTP 200
```

## Inventario: reparto de peticiones entre las réplicas

```
$ kubectl run (curlimages/curl) → 20 × GET http://inventario.inventario.svc:8080/activos?limit=1
200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 

$ kubectl logs -l app.kubernetes.io/name=inventario,app.kubernetes.io/component=api --prefix | grep '"msg":"petición"' | grep 6b11ae4e-0000-4000-8000  (peticiones por réplica)
      8 [pod/inventario-76694669f7-77kz4/api]
     12 [pod/inventario-76694669f7-t9czk/api]
```
