# Kubernetes homework – two-tier web application

Neptun code / namespace: `bom6cs`

## 1. Application overview

- **Nginx frontend** – serves a simple HTML page and forwards `/api/*` and `/health` requests to the Python backend.
- **Python backend** – Flask application with the endpoints `/api/message`, `/api/info`, `/api/compute` and `/health`.
- **Python load generator** – the same Docker image as the backend, started with `APP_MODE=load-generator`. It continuously sends `/api/compute` requests to the backend Service.
- **HPA** – scales the Python backend between 2 and 5 replicas based on CPU utilization.

## 2. Architecture

```
          Browser / HTTP client
                   |
                   | http://<NODE-IP>:31743
                   v
   +-------------------------------+
   | nginx-frontend (1 replica)    |  <- nginx-config ConfigMap
   | Service: NodePort 80:31743    |
   +-------------------------------+
                   |
                   | http://python-backend:18437 (Service DNS)
                   v
   +-------------------------------+
   | python-backend (2-5 replicas) |  <- python-hpa (CPU 50%)
   | Service: ClusterIP 18437:5000 |
   +-------------------------------+
                   ^
                   | http://python-backend:18437/api/compute
                   |
   +-------------------------------+
   | python-load-generator (1)     |  <- load-generator-config ConfigMap
   +-------------------------------+

   All components run in the bom6cs namespace.
```

## 3. Docker image creation

The image is pushed to Docker Hub, so every cluster node can pull it:

```bash
docker build -t zalan0418/python-homework:1.0 ./python-app
docker push zalan0418/python-homework:1.0
```

For the update experiment, change the message in `app.py` and build version `2.0`:

```bash
docker build -t zalan0418/python-homework:2.0 ./python-app
docker push zalan0418/python-homework:2.0
```

## 4. Kubernetes deployment

The plain manifests are in the `k8s/` directory.

```bash
kubectl create namespace bom6cs
kubectl apply -f k8s/
kubectl get all -n bom6cs
```

The frontend is available at `http://<KUBERNETES-NODE-IP>:31743`.

Updating the Nginx page (ConfigMap):

```bash
kubectl apply -f k8s/nginx-configmap.yaml
kubectl rollout restart deployment/nginx-frontend -n bom6cs
```

Updating the Python image (rolling update):

```bash
kubectl set image deployment/python-backend python-backend=zalan0418/python-homework:2.0 -n bom6cs
kubectl rollout status deployment/python-backend -n bom6cs
```

Before installing with Helm, remove the manually created resources:

```bash
kubectl delete -f k8s/
```

## 5. Load generation

The load generator reads its settings from the `load-generator-config` ConfigMap through `envFrom`:

| Parameter | Meaning | Initial value |
|---|---|---|
| `BACKEND_URL` | Python backend Service URL | `http://python-backend:18437` |
| `REQUEST_INTERVAL` | Delay between request batches (s) | `1` |
| `COMPUTE_DURATION` | Duration of each calculation (s) | `5` |
| `CONCURRENT_REQUESTS` | Simultaneous requests per batch | `3` |

In every batch it sends `CONCURRENT_REQUESTS` parallel requests (ThreadPoolExecutor) to
`/api/compute?seconds=COMPUTE_DURATION`, waits for them, logs the results or errors, then sleeps
`REQUEST_INTERVAL` seconds, forever.

Experiments:

| Experiment | REQUEST_INTERVAL | COMPUTE_DURATION | CONCURRENT_REQUESTS | Measured average CPU (HPA) |
|---|---|---|---|---|
| Low load | 10 | 1 | 1 | 15–31% of request, 2 replicas |
| Medium load | 2 | 5 | 3 | 132% of request, 5 replicas |
| High load | 1 | 10 | 10 | 312–406% of request, 355–410m per backend Pod (limit 500m), 5 replicas |

After changing the ConfigMap:

```bash
kubectl apply -f k8s/load-generator-configmap.yaml
kubectl rollout restart deployment/python-load-generator -n bom6cs
kubectl logs deployment/python-load-generator -n bom6cs
```

## 6. Resource management

| Component | CPU request | CPU limit | Memory request | Memory limit |
|---|---|---|---|---|
| Python backend | 100m | 500m | 128Mi | 256Mi |
| Nginx frontend | 50m | 250m | 64Mi | 128Mi |
| Load generator | 50m | 200m | 64Mi | 128Mi |

```bash
kubectl top pods -n bom6cs
kubectl top nodes
```

1. **Difference between CPU requests and limits:** the request is the amount of CPU reserved for
   the container; the scheduler uses it to place the Pod on a node. The limit is the maximum CPU the
   container may use.
2. **Exceeding the CPU limit:** the container is throttled – it gets less CPU time and runs slower,
   but it is not killed.
3. **Exceeding the memory limit:** the container is killed (OOMKilled) and restarted.
4. **CPU requests and HPA:** HPA computes CPU utilization as a percentage of the CPU request.
   Without a request the utilization cannot be calculated and the HPA cannot scale.
5. **Highest CPU consumer in the high-load experiment:** the Python backend Pods, because they
   perform the prime number calculation. The load generator and Nginx only send/forward requests.

## 7. HPA

`python-hpa` (autoscaling/v2) targets the `python-backend` Deployment with `minReplicas: 2`,
`maxReplicas: 5` and an average CPU utilization target of 50%.

Utilization = actual CPU usage / CPU request. With a 100m request, 50% means about 50m average
usage per Pod. The HPA calculates
`desiredReplicas = ceil(currentReplicas * currentUtilization / 50%)`, limited to the 2–5 range.
When the load increases, the average utilization rises above 50% and replicas are added; when the
load falls, the HPA removes replicas after its stabilization window (about 5 minutes) until it
reaches 2 again.

```bash
kubectl get hpa -n bom6cs -w
kubectl top pods -n bom6cs
kubectl describe hpa python-hpa -n bom6cs
```

- **Experiment A** – low load (10 / 1 / 1): the backend stayed at 2 replicas with 15–31% CPU for
  the whole observation. With the initial ConfigMap values (1 / 5 / 3) the load is already above the
  50% target, so the low-load values are needed to stay at 2 replicas.
- **Experiment B** – the load was increased from 10 / 1 / 1 to 1 / 5 / 3: 2 → 4 → 5 replicas within
  40 seconds. With the high load (1 / 10 / 10) the desired count was higher than 5
  (`ScalingLimited: TooManyReplicas`), but the HPA stopped at 5.
- **Experiment C** – load reduced to 10 / 1 / 1 at 17:56: CPU fell to about 10% within two minutes;
  after the 5-minute scale-down stabilization window the HPA scaled 5 → 2 at 18:03.

## 8. Fault tolerance

```bash
kubectl get pods -n bom6cs
kubectl delete pod <PYTHON-POD-NAME> -n bom6cs
kubectl get pods -n bom6cs -w
kubectl delete pod <NGINX-POD-NAME> -n bom6cs
kubectl get pods -n bom6cs -w
```

After deleting a Pod, the ReplicaSet immediately created a replacement Pod. The application stayed
available through the `python-backend` Service and Nginx, because the remaining backend Pod
continued to serve requests. After the Nginx Pod was recreated, the frontend was reachable again.
The explanations are in `README.txt`.

## 9. Helm

Chart: `helm/webapp` (chart name `bom6csHW`), release name `webapp`, namespace `bom6cs`.

```bash
helm lint ./helm/webapp
helm template webapp ./helm/webapp --namespace bom6cs
./deploy.sh
helm list -n bom6cs
helm status webapp -n bom6cs
helm get values webapp -n bom6cs
```

Upgrade: change a value in `helm/webapp/values.yaml` (for example
`loadGenerator.config.requestInterval`) and run `./deploy.sh` again. The ConfigMap checksum
annotation restarts the load generator, so the new value reaches the running application.

Uninstall:

```bash
helm uninstall webapp -n bom6cs
```

This removes every resource created by the release (Deployments, ReplicaSets, Pods, Services,
ConfigMaps, HPA). The `bom6cs` namespace is not removed, because it was created with
`--create-namespace` and is not part of the release. Running `./deploy.sh` again installs the
application anew.

## 10. Test results

Test environment: the course Kubernetes cluster (Kubernetes v1.30.14, one control-plane and four
worker nodes), accessed through the jump server, Helm v3.22.2. The frontend was called through a
worker node: `http://10.254.0.88:31743`. Tests 1–13 used the manifests in `k8s/`, tests 14–16 the
Helm chart.

| No. | Test | Result |
|---|---|---|
| 1 | Access the frontend | Passed – Nginx returns the HTML page |
| 2 | Call `/api/message` | Passed – Python returns JSON |
| 3 | Call `/api/info` repeatedly | Passed – two different hostnames |
| 4 | Call `/api/compute` | Passed – 5.0 s calculation |
| 5 | Inspect backend replicas | Passed – 2 Python Pods running |
| 6 | Inspect resource consumption | Passed – `kubectl top` shows CPU and memory |
| 7 | Increase load-generator workload | Passed – 15–31% (low), 132% (medium), 312–406% (high) |
| 8 | Observe HPA | Passed – 2 → 4 → 5, never above 5 |
| 9 | Reduce generated load | Passed – 5 → 2 after the stabilization window |
| 10 | Delete a Python Pod | Passed – replacement Pod running in 5 s |
| 11 | Delete the Nginx Pod | Passed – replacement Pod running in 5 s |
| 12 | Change a ConfigMap | Passed – new HTML page served |
| 13 | Upgrade a Python image | Passed – rolling update 1.0 → 2.0 |
| 14 | Deploy using Helm | Passed – all resources installed |
| 15 | Upgrade using Helm | Passed – new value reached the load generator |
| 16 | Uninstall using Helm | Passed – release removed, namespace kept |

### Ports

```
$ kubectl get svc -A --no-headers | grep -E '31743|18437' || echo 'ports 31743 and 18437 are free'
ports 31743 and 18437 are free
```

### Working Nginx frontend

```
$ curl -s http://10.254.0.88:31743/
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Kubernetes homework</title>
</head>
<body>
  <h1>Kubernetes homework</h1>
  <button onclick="call('/api/message')">Get message</button>
  <button onclick="call('/api/info')">Get backend info</button>
  <button onclick="call('/api/compute?seconds=5')">Run computation</button>
  ...
```

### Communication with the Python backend

```
$ curl -s http://10.254.0.88:31743/api/message
{"application":"Kubernetes homework","message":"Hello from Python!"}

$ curl -s 'http://10.254.0.88:31743/api/compute?seconds=5'
{"calculation":"prime numbers","execution_time":5.0,"hostname":"python-backend-dbddc658d-ld78h","result":19774}

$ curl -s -i http://10.254.0.88:31743/health | head -1
HTTP/1.1 200 OK
```

### Two or more different backend hostnames

```
$ for i in 1 2 3 4 5 6; do curl -s http://10.254.0.88:31743/api/info; echo; done
{"hostname":"python-backend-dbddc658d-ld78h","version":"1.0"}
{"hostname":"python-backend-dbddc658d-f2n8z","version":"1.0"}
{"hostname":"python-backend-dbddc658d-ld78h","version":"1.0"}
{"hostname":"python-backend-dbddc658d-ld78h","version":"1.0"}
{"hostname":"python-backend-dbddc658d-f2n8z","version":"1.0"}
{"hostname":"python-backend-dbddc658d-ld78h","version":"1.0"}
```

### Backend replicas

```
$ kubectl get deploy,svc,hpa,configmap -n bom6cs
NAME                                    READY   UP-TO-DATE   AVAILABLE   AGE
deployment.apps/nginx-frontend          1/1     1            1           10s
deployment.apps/python-backend          2/2     2            2           10s
deployment.apps/python-load-generator   1/1     1            1           10s

NAME                     TYPE        CLUSTER-IP       EXTERNAL-IP   PORT(S)        AGE
service/nginx-frontend   NodePort    10.103.137.198   <none>        80:31743/TCP   10s
service/python-backend   ClusterIP   10.102.228.86    <none>        18437/TCP      10s

NAME                                             REFERENCE                   TARGETS              MINPODS   MAXPODS   REPLICAS   AGE
horizontalpodautoscaler.autoscaling/python-hpa   Deployment/python-backend   cpu: <unknown>/50%   2         5         0          10s

NAME                              DATA   AGE
configmap/load-generator-config   4      11s
configmap/nginx-config            2      11s
```

```
$ kubectl get deploy,rs,pods,svc,hpa -n bom6cs -l 'app in (python-backend,nginx-frontend,python-load-generator)'
NAME                                               DESIRED   CURRENT   READY   AGE
replicaset.apps/nginx-frontend-77bf8d9c99          1         1         1       32s
replicaset.apps/python-backend-dbddc658d           2         2         2       31s
replicaset.apps/python-load-generator-7cb556c54c   1         1         1       32s

NAME                                         READY   STATUS    RESTARTS   AGE
pod/nginx-frontend-77bf8d9c99-dztgr          1/1     Running   0          32s
pod/python-backend-dbddc658d-f2n8z           1/1     Running   0          31s
pod/python-backend-dbddc658d-ld78h           1/1     Running   0          30s
pod/python-load-generator-7cb556c54c-fhl89   1/1     Running   0          32s
```

The `bom6cs` namespace also contains resources of an earlier homework (`cowsay-*`, `hello-*`);
they are left out of the outputs above.

### CPU consumption during load generation

Low load (10 / 1 / 1), Experiment A – the backend stays at 2 replicas:

```
$ kubectl get configmap load-generator-config -n bom6cs -o jsonpath={.data}
{"BACKEND_URL":"http://python-backend:18437","COMPUTE_DURATION":"1","CONCURRENT_REQUESTS":"1","REQUEST_INTERVAL":"10"}

18:10:12 cpu: 0%/50% replicas=2
18:10:32 cpu: 15%/50% replicas=2
18:10:52 cpu: 29%/50% replicas=2
18:11:12 cpu: 27%/50% replicas=2
18:11:33 cpu: 17%/50% replicas=2
18:11:53 cpu: 28%/50% replicas=2
18:12:13 cpu: 31%/50% replicas=2

$ kubectl logs deployment/python-load-generator -n bom6cs --tail=3
2026-12-15 18:12:05,514 INFO 200 {"calculation":"prime numbers","execution_time":1.0,"hostname":"python-backend-dbddc658d-wkxd2","result":12343}
2026-12-15 18:12:16,551 INFO 200 {"calculation":"prime numbers","execution_time":1.0,"hostname":"python-backend-dbddc658d-wkxd2","result":13267}
2026-12-15 18:12:27,563 INFO 200 {"calculation":"prime numbers","execution_time":1.0,"hostname":"python-backend-dbddc658d-wkxd2","result":12744}

$ kubectl top pods -n bom6cs -l 'app in (python-backend,nginx-frontend,python-load-generator)'
NAME                                     CPU(cores)   MEMORY(bytes)
nginx-frontend-7777f698c-gfwbx           0m           7Mi
python-backend-dbddc658d-ct74n           1m           26Mi
python-backend-dbddc658d-wkxd2           49m          26Mi
python-load-generator-5b9fb66bd9-pmlfx   1m           26Mi
```

Medium load (2 / 5 / 3):

```
$ kubectl logs deployment/python-load-generator -n bom6cs --tail=3
2026-12-15 17:51:41,199 INFO 200 {"calculation":"prime numbers","execution_time":5.0,"hostname":"python-backend-dbddc658d-ld78h","result":35283}
2026-12-15 17:51:41,206 INFO 200 {"calculation":"prime numbers","execution_time":5.0,"hostname":"python-backend-dbddc658d-7s7s7","result":34830}
2026-12-15 17:51:41,214 INFO 200 {"calculation":"prime numbers","execution_time":5.0,"hostname":"python-backend-dbddc658d-cf6m8","result":35288}

$ kubectl top pods -n bom6cs -l 'app in (python-backend,nginx-frontend,python-load-generator)'
NAME                                     CPU(cores)   MEMORY(bytes)
nginx-frontend-77bf8d9c99-dztgr          0m           4Mi
python-backend-dbddc658d-2rt22           332m         27Mi
python-backend-dbddc658d-7s7s7           213m         27Mi
python-backend-dbddc658d-cf6m8           1m           27Mi
python-backend-dbddc658d-f2n8z           113m         27Mi
python-backend-dbddc658d-ld78h           1m           27Mi
python-load-generator-5b87bcfc87-vsjzn   1m           27Mi

$ kubectl get hpa python-hpa -n bom6cs
NAME         REFERENCE                   TARGETS         MINPODS   MAXPODS   REPLICAS   AGE
python-hpa   Deployment/python-backend   cpu: 132%/50%   2         5         5          4m36s
```

High load (1 / 10 / 10) – the Python backend Pods consume almost all CPU, close to their 500m
limit, while Nginx and the load generator use almost nothing:

```
$ kubectl top pods -n bom6cs -l 'app in (python-backend,nginx-frontend,python-load-generator)'
NAME                                     CPU(cores)   MEMORY(bytes)
nginx-frontend-77bf8d9c99-dztgr          0m           4Mi
python-backend-dbddc658d-2rt22           373m         27Mi
python-backend-dbddc658d-7s7s7           406m         27Mi
python-backend-dbddc658d-cf6m8           48m          27Mi
python-backend-dbddc658d-f2n8z           355m         27Mi
python-backend-dbddc658d-ld78h           410m         27Mi
python-load-generator-657747f9d5-mbf58   3m           28Mi

$ kubectl top nodes
NAME     CPU(cores)   CPU%   MEMORY(bytes)   MEMORY%
master   693m         17%    2158Mi          27%
node-1   6064m        75%    4528Mi          28%
node-2   3021m        75%    3255Mi          41%
node-3   6447m        80%    4686Mi          29%
node-4   3147m        78%    2977Mi          37%
```

### HPA scaling from two to more replicas

Load increased from 10 / 1 / 1 to 1 / 5 / 3 at 18:12:

```
18:13:02 cpu: 54%/50% replicas=2
18:13:10 cpu: 122%/50% replicas=2
18:13:30 cpu: 321%/50% replicas=4
18:13:50 cpu: 352%/50% replicas=5
18:14:10 cpu: 202%/50% replicas=5
18:14:30 cpu: 168%/50% replicas=5
18:15:11 cpu: 218%/50% replicas=5

$ kubectl describe hpa python-hpa -n bom6cs
Metrics:                                               ( current / target )
  resource cpu on pods  (as a percentage of request):  268% (268m) / 50%
Min replicas:                                          2
Max replicas:                                          5
Deployment pods:                                       5 current / 5 desired
Conditions:
  Type            Status  Reason            Message
  ----            ------  ------            -------
  AbleToScale     True    ReadyForNewScale  recommended size matches current size
  ScalingActive   True    ValidMetricFound  the HPA was able to successfully calculate a replica count from cpu resource utilization (percentage of request)
  ScalingLimited  True    TooManyReplicas   the desired replica count is more than the maximum replica count
Events:
  Normal   SuccessfulRescale  2m22s  horizontal-pod-autoscaler  New size: 4; reason: cpu resource utilization (percentage of request) above target
  Normal   SuccessfulRescale  2m7s   horizontal-pod-autoscaler  New size: 5; reason: cpu resource utilization (percentage of request) above target
```

High load (1 / 10 / 10) – the HPA would need more than 5 replicas, but stays at 5:

```
17:52:27 cpu: 348%/50% replicas=5
17:53:08 cpu: 368%/50% replicas=5
17:54:49 cpu: 406%/50% replicas=5
17:56:09 cpu: 401%/50% replicas=5

$ kubectl describe hpa python-hpa -n bom6cs
Metrics:                                               ( current / target )
  resource cpu on pods  (as a percentage of request):  312% (312m) / 50%
Deployment pods:                                       5 current / 5 desired
  ScalingLimited  True    TooManyReplicas      the desired replica count is more than the maximum replica count
```

### HPA scaling back to two replicas

Load reduced to 10 / 1 / 1 at 17:56:

```
17:56:55 cpu: 312%/50% replicas=5
17:57:56 cpu: 252%/50% replicas=5
17:58:16 cpu: 63%/50% replicas=5
17:58:36 cpu: 12%/50% replicas=5
18:00:17 cpu: 11%/50% replicas=5
18:02:18 cpu: 13%/50% replicas=5
18:03:18 cpu: 12%/50% replicas=5
18:03:38 cpu: 19%/50% replicas=2

$ kubectl describe hpa python-hpa -n bom6cs
Metrics:                                               ( current / target )
  resource cpu on pods  (as a percentage of request):  19% (19m) / 50%
Deployment pods:                                       2 current / 2 desired
Events:
  Normal   SuccessfulRescale  15m  horizontal-pod-autoscaler  New size: 4; reason: cpu resource utilization (percentage of request) above target
  Normal   SuccessfulRescale  15m  horizontal-pod-autoscaler  New size: 5; reason: cpu resource utilization (percentage of request) above target
  Normal   SuccessfulRescale  27s  horizontal-pod-autoscaler  New size: 2; reason: All metrics below target
```

### Fault tolerance

A Python Pod was deleted while the HPA held 5 replicas. The ReplicaSet created a replacement Pod
within 5 seconds, requests kept being served through the Service and Nginx (also by the new Pod),
and the HPA replica count did not change.

```
$ kubectl get pods -n bom6cs -l app=python-backend
NAME                             READY   STATUS    RESTARTS   AGE
python-backend-dbddc658d-929rr   1/1     Running   0          3m48s
python-backend-dbddc658d-ct74n   1/1     Running   0          7m35s
python-backend-dbddc658d-kmdxm   1/1     Running   0          3m33s
python-backend-dbddc658d-q2m77   1/1     Running   0          3m48s
python-backend-dbddc658d-wkxd2   1/1     Running   0          7m35s

$ kubectl delete pod python-backend-dbddc658d-929rr -n bom6cs --wait=false
pod "python-backend-dbddc658d-929rr" deleted

$ kubectl get pods -n bom6cs -l app=python-backend -w
NAME                             READY   STATUS        RESTARTS   AGE
python-backend-dbddc658d-929rr   1/1     Terminating   0          3m48s
python-backend-dbddc658d-ct74n   1/1     Running       0          7m35s
python-backend-dbddc658d-kmdxm   1/1     Running       0          3m33s
python-backend-dbddc658d-n4j42   0/1     Pending       0          0s
python-backend-dbddc658d-q2m77   1/1     Running       0          3m48s
python-backend-dbddc658d-wkxd2   1/1     Running       0          7m35s
python-backend-dbddc658d-n4j42   0/1     ContainerCreating   0          0s
python-backend-dbddc658d-n4j42   0/1     Running             0          4s
python-backend-dbddc658d-n4j42   1/1     Running             0          5s

$ for i in 1 2 3; do curl -s http://10.254.0.88:31743/api/info; echo; done
{"hostname":"python-backend-dbddc658d-q2m77","version":"1.0"}
{"hostname":"python-backend-dbddc658d-wkxd2","version":"1.0"}
{"hostname":"python-backend-dbddc658d-n4j42","version":"1.0"}

$ kubectl get hpa python-hpa -n bom6cs
NAME         REFERENCE                   TARGETS         MINPODS   MAXPODS   REPLICAS   AGE
python-hpa   Deployment/python-backend   cpu: 149%/50%   2         5         5          8m

$ kubectl delete pod nginx-frontend-77bf8d9c99-dztgr -n bom6cs
pod "nginx-frontend-77bf8d9c99-dztgr" deleted

$ kubectl get pods -n bom6cs -l app=nginx-frontend -w
NAME                              READY   STATUS              RESTARTS   AGE
nginx-frontend-77bf8d9c99-dztgr   1/1     Terminating         0          17m
nginx-frontend-77bf8d9c99-hsjgj   0/1     Pending             0          1s
nginx-frontend-77bf8d9c99-hsjgj   0/1     ContainerCreating   0          2s
nginx-frontend-77bf8d9c99-hsjgj   1/1     Running             0          5s

$ curl -s http://10.254.0.88:31743/ | grep '<h1>'
  <h1>Kubernetes homework</h1>
```

### ConfigMap change

The `<h1>` heading in `k8s/nginx-configmap.yaml` was changed to
`Kubernetes homework - updated page`:

```
$ kubectl apply -f k8s/nginx-configmap.yaml
configmap/nginx-config configured

$ kubectl rollout restart deployment/nginx-frontend -n bom6cs
deployment.apps/nginx-frontend restarted

$ curl -s http://10.254.0.88:31743/ | grep '<h1>'
  <h1>Kubernetes homework - updated page</h1>
```

Load-generator ConfigMap change (medium → high load):

```
$ kubectl patch configmap load-generator-config -n bom6cs --type merge -p '{"data":{"REQUEST_INTERVAL":"1","COMPUTE_DURATION":"10","CONCURRENT_REQUESTS":"10"}}'
configmap/load-generator-config patched

$ kubectl rollout restart deployment/python-load-generator -n bom6cs
deployment.apps/python-load-generator restarted
```

### Python image upgrade (rolling update)

The message in `app.py` was changed to `Hello from Python version 2.0!` and pushed as
`zalan0418/python-homework:2.0`.

```
$ curl -s http://10.254.0.88:31743/api/message
{"application":"Kubernetes homework","message":"Hello from Python!"}

$ kubectl set image deployment/python-backend python-backend=zalan0418/python-homework:2.0 -n bom6cs
deployment.apps/python-backend image updated

$ kubectl rollout status deployment/python-backend -n bom6cs
deployment "python-backend" successfully rolled out

$ kubectl get rs -n bom6cs -l app=python-backend
NAME                       DESIRED   CURRENT   READY   AGE
python-backend-d75d888ff   2         2         2       20s
python-backend-dbddc658d   0         0         0       18m

$ kubectl describe deployment python-backend -n bom6cs
StrategyType:           RollingUpdate
RollingUpdateStrategy:  25% max unavailable, 25% max surge
    Image:      zalan0418/python-homework:2.0
  Normal  ScalingReplicaSet  20s   deployment-controller  Scaled up replica set python-backend-d75d888ff to 1
  Normal  ScalingReplicaSet  10s   deployment-controller  Scaled down replica set python-backend-dbddc658d to 1 from 2
  Normal  ScalingReplicaSet  9s    deployment-controller  Scaled up replica set python-backend-d75d888ff to 2 from 1
  Normal  ScalingReplicaSet  1s    deployment-controller  Scaled down replica set python-backend-dbddc658d to 0 from 1

$ curl -s http://10.254.0.88:31743/api/message
{"application":"Kubernetes homework","message":"Hello from Python version 2.0!"}

$ curl -s http://10.254.0.88:31743/api/info
{"hostname":"python-backend-d75d888ff-vbvqn","version":"2.0"}
```

### Helm installation and upgrade

```
$ helm lint ./helm/webapp
==> Linting ./helm/webapp
[INFO] Chart.yaml: icon is recommended

1 chart(s) linted, 0 chart(s) failed

$ ./deploy.sh
Installing release webapp...
NAME: webapp
LAST DEPLOYED: Tue Dec 15 18:05:42 2026
NAMESPACE: bom6cs
STATUS: deployed
REVISION: 1

$ helm list -n bom6cs
NAME    NAMESPACE  REVISION  UPDATED                                  STATUS    CHART           APP VERSION
webapp  bom6cs     1         2026-12-15 18:05:42.730401845 +0000 UTC  deployed  bom6csHW-1.0.0  1.0

$ helm get values webapp -n bom6cs
USER-SUPPLIED VALUES:
null
```

Upgrade after changing `loadGenerator.config.requestInterval` from 1 to 3 in `values.yaml`:

```
$ ./deploy.sh
Upgrading release webapp...
Release "webapp" has been upgraded. Happy Helming!
NAME: webapp
LAST DEPLOYED: Tue Dec 15 18:05:56 2026
NAMESPACE: bom6cs
STATUS: deployed
REVISION: 2

$ kubectl get configmap load-generator-config -n bom6cs -o jsonpath={.data}
{"BACKEND_URL":"http://python-backend:18437","COMPUTE_DURATION":"5","CONCURRENT_REQUESTS":"3","REQUEST_INTERVAL":"3"}

$ kubectl get pods -n bom6cs -l app=python-load-generator
NAME                                     READY   STATUS        RESTARTS   AGE
python-load-generator-66497ddb7b-k7qsw   1/1     Running       0          5s
python-load-generator-fd4874745-xcx5b    1/1     Terminating   0          18s

$ kubectl logs python-load-generator-66497ddb7b-k7qsw -n bom6cs | head -1
2026-12-15 18:06:01,056 INFO Load generator: url=http://python-backend:18437 interval=3.0 duration=5.0 concurrency=3
```

### Helm uninstall

```
$ helm uninstall webapp -n bom6cs
release "webapp" uninstalled

$ helm list -n bom6cs
NAME	NAMESPACE	REVISION	UPDATED	STATUS	CHART	APP VERSION

$ kubectl get namespace bom6cs
NAME     STATUS   AGE
bom6cs   Active   12d

$ ./deploy.sh
Installing release webapp...
STATUS: deployed
REVISION: 1

$ kubectl get pods -n bom6cs -l 'app in (python-backend,nginx-frontend,python-load-generator)'
NAME                                    READY   STATUS    RESTARTS   AGE
nginx-frontend-7777f698c-tfrg2          1/1     Running   0          9s
python-backend-dbddc658d-6b7ql          1/1     Running   0          9s
python-backend-dbddc658d-b5hnm          1/1     Running   0          9s
python-load-generator-fd4874745-zqglx   1/1     Running   0          9s

$ curl -s http://10.254.0.88:31743/api/message
{"application":"Kubernetes homework","message":"Hello from Python!"}
```

After uninstalling, all resources of the release were removed; only the namespace (and the
unrelated resources of the earlier homework in it) remained.
