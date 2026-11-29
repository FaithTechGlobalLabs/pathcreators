#!/usr/bin/env bash
# ADR-005 evidence: checks a provisioned and deployed pair of teams. Exits non-zero on any FAIL.
#
#   spikes/E02.S3/cluster/verify.sh EVENT TEAM_A TEAM_B
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=env.sh
. "$here/env.sh"
# shellcheck source=names.sh
. "$here/names.sh"
guard_cluster

event=${1:?event}; a=${2:?team a}; b=${3:?team b}
team_names "$event" "$a"; ns_a=$TEAM_NS
team_names "$event" "$b"; ns_b=$TEAM_NS
# Database names come from the platform's namespace mapping.
db_a=$(kubectl get ns "$ns_a" -o jsonpath='{.metadata.annotations.pathcreators\.io/db}')
db_b=$(kubectl get ns "$ns_b" -o jsonpath='{.metadata.annotations.pathcreators\.io/db}')
host_a="$a.$event.apps.$PC_STAGING_DOMAIN"; host_b="$b.$event.apps.$PC_STAGING_DOMAIN"
sa_a="$SPIKE_RUN/teams/$event-$a/deploy-kubeconfig"
https=$PC_STAGING_HTTPS_PORT
ca="$SPIKE_RUN/ca.crt"
kubectl -n cert-manager get secret pathcreators-local-ca -o jsonpath='{.data.ca\.crt}' | base64 -d >"$ca"

pass=0; fail=0
ok() { pass=$((pass + 1)); printf '  PASS  %s\n' "$1"; }
bad() { fail=$((fail + 1)); printf '  FAIL  %s\n' "$1"; [ -n "${2:-}" ] && printf '        %s\n' "$2"; }
section() { printf '\n== %s\n' "$1"; }
# expect_ok DESC CMD...       the command succeeds
expect_ok() { local d=$1; shift; local out; if out=$("$@" 2>&1); then ok "$d"; else bad "$d" "$(echo "$out" | tail -2)"; fi; }
# expect_fail DESC PATTERN CMD...   the command fails and its output matches PATTERN
expect_fail() {
  local d=$1 pat=$2; shift 2; local out
  if out=$("$@" 2>&1); then bad "$d" "unexpectedly succeeded: $(echo "$out" | tail -1)"
  elif echo "$out" | grep -Eqi -- "$pat"; then ok "$d  [$(echo "$out" | grep -Eio -m1 -- "$pat" | head -1)]"
  else bad "$d" "failed for another reason: $(echo "$out" | tail -2)"; fi
}
ksa() { kubectl --kubeconfig "$sa_a" "$@"; }
# expect_no DESC VERB RESOURCE: the deploy identity is not allowed to
expect_no() { local d=$1; shift; local got; got=$(ksa auth can-i "$@" 2>/dev/null); if [ "$got" = no ]; then ok "$d  [can-i $*: no]"; else bad "$d" "can-i $*: $got"; fi; }
curl_app() { curl -sS --max-time 10 --cacert "$ca" --resolve "$1:$https:127.0.0.1" "https://$1:$https${2:-/}"; }
# Probe TCP reachability from inside a team's app pod (its own network identity).
probe() { kubectl -n "$1" exec deploy/web -- python -c "import socket; socket.create_connection(('$2', $3), timeout=3); print('open')"; }
# Python in a team's app pod, with the app's own DB connection code (TLS, verify-full).
pyapp() { local ns=$1; shift; kubectl -n "$ns" exec deploy/web -- python -c "import sys, app; $*"; }
dbtry() {
  kubectl -n "$1" exec deploy/web -- python -c 'import sys, app
c = app.connect(sys.argv[1] if len(sys.argv) > 1 else None)
print("connected to", c.run("select current_database()")[0][0])' "${@:2}"
}
dry_create() { kubectl --kubeconfig "$sa_a" create --dry-run=server -f -; }

section "Namespace template (HOST-01, HOST-03)"
for ns in "$ns_a" "$ns_b"; do
  expect_ok "$ns: ResourceQuota, LimitRange, default-deny NetworkPolicy present" \
    kubectl -n "$ns" get resourcequota/team limitrange/team networkpolicy/default-deny
  labels=$(kubectl get ns "$ns" -o jsonpath='{.metadata.labels}')
  if echo "$labels" | grep -q '"pathcreators.io/team-routes":"allowed"' && echo "$labels" | grep -q '"pod-security.kubernetes.io/enforce":"restricted"'; then
    ok "$ns: labelled for team routes, event, team; Pod Security 'restricted'"
  else bad "$ns labels" "$labels"; fi
done
team_names bn1 x-lumen; n1=$TEAM_NS; team_names bn1-x lumen; n2=$TEAM_NS
[ "$n1" != "$n2" ] && ok "names do not collide: bn1 + x-lumen -> $n1, bn1-x + lumen -> $n2" || bad "name collision" "$n1 = $n2"
node=$(kubectl -n "$ns_a" get pod -l app.kubernetes.io/name=web -o jsonpath='{.items[0].spec.nodeName}')
pool=$(kubectl get node "$node" -o jsonpath='{.metadata.labels.pathcreators\.io/pool}')
[ "$pool" = teams ] && ok "$a's pod runs on the teams pool ($node)" || bad "$a's pod placement" "$node pool=$pool"

section "Deploy identity: namespace-scoped RBAC (HOST-04)"
expect_ok "deploy SA reads its own Deployment" ksa get deployment web
expect_ok "deploy SA may patch Deployments in its namespace" bash -c "[ \"\$(kubectl --kubeconfig '$sa_a' auth can-i patch deployments)\" = yes ]"
expect_fail "deploy SA cannot list pods in team $b" "forbidden" ksa -n "$ns_b" get pods
expect_fail "deploy SA cannot create a Deployment in team $b" "forbidden" ksa -n "$ns_b" create deployment x --image=busybox --dry-run=server
expect_fail "deploy SA cannot read the platform namespace" "forbidden" ksa -n pathcreators-system get pods
expect_fail "deploy SA cannot list namespaces" "forbidden" ksa get namespaces
expect_fail "deploy SA cannot read Secrets through the API" "forbidden" ksa get secret team-db
expect_fail "deploy SA cannot exec into pods" "forbidden" ksa exec deploy/web -- true
expect_fail "deploy SA cannot delete the ResourceQuota" "forbidden" ksa delete resourcequota team --dry-run=server
expect_fail "deploy SA cannot delete a NetworkPolicy" "forbidden" ksa delete networkpolicy default-deny --dry-run=server
expect_fail "deploy SA cannot grant itself more (RoleBinding to admin)" "forbidden" ksa create rolebinding x --clusterrole=admin --serviceaccount="$ns_a:deploy" --dry-run=server
expect_fail "deploy SA cannot create a Role" "forbidden" ksa create role x --verb=get --resource=secrets --dry-run=server
expect_no "deploy SA cannot create RoleBindings" create rolebindings.rbac.authorization.k8s.io
expect_no "deploy SA cannot escalate Roles" escalate roles.rbac.authorization.k8s.io
expect_no "deploy SA cannot bind ClusterRoles" bind clusterroles.rbac.authorization.k8s.io
expect_no "deploy SA cannot impersonate" impersonate serviceaccounts
expect_no "deploy SA cannot request ServiceAccount tokens" create serviceaccounts --subresource=token
expect_fail "deploy SA cannot claim team $b's hostname with its own HTTPRoute" "forbidden" dry_create <<YAML
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata: { name: hijack }
spec:
  parentRefs: [{ kind: ListenerSet, namespace: pathcreators-gateway, name: apps-$event }]
  hostnames: ["$host_b"]
  rules: [{ backendRefs: [{ name: web, port: 80 }] }]
YAML
# Documented, not a failure: inside its own namespace the deploy identity can mount the
# namespace's Secrets into a pod it creates. Those are the team's own credentials.
expect_ok "as documented: the deploy SA can create a Deployment mounting its own namespace's DB Secret" dry_create <<YAML
apiVersion: apps/v1
kind: Deployment
metadata: { name: mount-secret }
spec:
  selector: { matchLabels: { app: m } }
  template:
    metadata: { labels: { app: m } }
    spec:
      nodeSelector: { pathcreators.io/pool: teams }
      tolerations: [{ key: pathcreators.io/pool, operator: Equal, value: teams, effect: NoSchedule }]
      volumes: [{ name: s, secret: { secretName: team-db } }]
      containers: [{ name: c, image: busybox, volumeMounts: [{ name: s, mountPath: /s }] }]
YAML
sa_mount="$(kubectl -n "$ns_a" get sa default -o jsonpath='{.automountServiceAccountToken}')/$(kubectl -n "$ns_a" get sa deploy -o jsonpath='{.automountServiceAccountToken}')"
vols=$(kubectl -n "$ns_a" get pod -l app.kubernetes.io/name=web -o jsonpath='{.items[0].spec.volumes[*].name}')
if [ "$sa_mount" = false/false ] && ! echo "$vols" | grep -q kube-api-access; then
  ok "no API token in team pods (default and deploy SAs: automountServiceAccountToken=false; pod volumes: $vols)"
else bad "token automount" "$sa_mount; $vols"; fi

section "Services cannot lead out of the namespace (admission policy)"
expect_fail "deploy SA cannot create an ExternalName Service" "ExternalName are not allowed" \
  ksa create service externalname ext --external-name=pathcreators-postgres.pathcreators-system.svc.cluster.local --dry-run=server
expect_fail "deploy SA cannot turn Service web into an ExternalName" "ExternalName are not allowed" \
  bash -c "kubectl --kubeconfig '$sa_a' get service web -o json | jq '.spec = {type: \"ExternalName\", externalName: \"web.$ns_b.svc.cluster.local\"}' | kubectl --kubeconfig '$sa_a' replace --dry-run=server -f -"
expect_fail "deploy SA cannot create a Service with externalIPs" "externalIPs are not allowed" dry_create <<YAML
apiVersion: v1
kind: Service
metadata: { name: eip }
spec:
  selector: { app.kubernetes.io/name: web }
  externalIPs: [10.43.0.10]
  ports: [{ port: 53, targetPort: 8080 }]
YAML
expect_fail "not even cluster-admin can add an ExternalName Service to a team namespace" "ExternalName are not allowed" \
  kubectl -n "$ns_a" create service externalname ext --external-name=example.com --dry-run=server
# Does Envoy Gateway follow an ExternalName backend? Probe outside team namespaces (where the
# policy does not apply), in a namespace carrying the labels the event's listener accepts.
kubectl delete namespace pc-extname-probe --ignore-not-found --wait=true --timeout=120s >/dev/null
kubectl create namespace pc-extname-probe >/dev/null
kubectl label namespace pc-extname-probe pathcreators.io/team-routes=allowed "pathcreators.io/event=$event" >/dev/null
kubectl -n pc-extname-probe create service externalname web --external-name="web.$ns_b.svc.cluster.local" >/dev/null
kubectl apply -f - >/dev/null <<YAML
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata: { name: probe, namespace: pc-extname-probe }
spec:
  parentRefs: [{ kind: ListenerSet, namespace: pathcreators-gateway, name: apps-$event, sectionName: https }]
  hostnames: ["extname-probe.$event.apps.$PC_STAGING_DOMAIN"]
  rules: [{ backendRefs: [{ name: web, port: 80 }] }]
YAML
sleep 5
resolved=$(kubectl -n pc-extname-probe get httproute probe -o jsonpath='{.status.parents[0].conditions[?(@.type=="ResolvedRefs")].status}/{.status.parents[0].conditions[?(@.type=="ResolvedRefs")].reason}')
probe_page=$(curl_app "extname-probe.$event.apps.$PC_STAGING_DOMAIN" 2>&1 | head -c 300 | tr '\n' ' ')
if echo "$probe_page" | grep -q "Hello from $b"; then
  echo "  INFO  Envoy Gateway FOLLOWS ExternalName backends: a route to an ExternalName Service served team $b's internal Service (ResolvedRefs $resolved). The policy above is required."
else
  echo "  INFO  Envoy Gateway did not serve the ExternalName target (ResolvedRefs $resolved; response: $(echo "$probe_page" | cut -c1-120)). The policy blocks it either way."
fi
kubectl delete namespace pc-extname-probe --wait=false >/dev/null

section "Quota and limits (D-07)"
expect_fail "no LoadBalancer Service (only way in is the Gateway)" "exceeded quota" ksa create service loadbalancer lb --tcp=80:8080 --dry-run=server
expect_fail "no NodePort Service" "exceeded quota" ksa create service nodeport np --tcp=80:8080 --dry-run=server
expect_fail "workload off the teams pool is refused (admission policy)" "teams node pool" ksa create deployment stray --image=busybox --dry-run=server
cat >"$SPIKE_RUN/big.yaml" <<YAML
apiVersion: apps/v1
kind: Deployment
metadata: { name: big }
spec:
  replicas: 1
  selector: { matchLabels: { app: big } }
  template:
    metadata: { labels: { app: big } }
    spec:
      nodeSelector: { pathcreators.io/pool: teams }
      tolerations: [{ key: pathcreators.io/pool, operator: Equal, value: teams, effect: NoSchedule }]
      securityContext: { runAsNonRoot: true, runAsUser: 10001, seccompProfile: { type: RuntimeDefault } }
      containers:
        - name: big
          image: busybox
          resources: { limits: { memory: 2Gi } }
          securityContext: { allowPrivilegeEscalation: false, capabilities: { drop: [ALL] } }
YAML
ksa apply -f "$SPIKE_RUN/big.yaml" >/dev/null 2>&1
sleep 4
msg=$(ksa get rs -l app=big -o jsonpath='{.items[0].status.conditions[0].message}' 2>&1)
echo "$msg" | grep -qi "maximum memory usage per Container is 512Mi" && ok "a 2Gi container is refused by the LimitRange  [max 512Mi]" || bad "LimitRange max" "$msg"
sed 's/name: big/name: third/; s/app: big/app: third/g; s/memory: 2Gi/memory: 64Mi/' "$SPIKE_RUN/big.yaml" >"$SPIKE_RUN/third.yaml"
expect_fail "a third Deployment exceeds count/deployments.apps=2" "exceeded quota" ksa create -f "$SPIKE_RUN/third.yaml" --dry-run=server
ksa delete deployment big --wait=false >/dev/null 2>&1
ksa scale deployment web --replicas=8 >/dev/null
sleep 6
running=$(kubectl -n "$ns_a" get pods -l app.kubernetes.io/name=web --no-headers 2>/dev/null | wc -l | tr -d ' ')
rsmsg=$(kubectl -n "$ns_a" get rs -l app.kubernetes.io/name=web -o jsonpath='{range .items[*]}{.status.conditions[0].message}{end}')
[ "$running" -le 4 ] && echo "$rsmsg" | grep -qi "exceeded quota" && ok "scaling to 8 replicas stops at the pod quota ($running pods)" || bad "pod quota" "$running pods; $rsmsg"
ksa scale deployment web --replicas=1 >/dev/null
kubectl -n "$ns_a" rollout status deployment/web --timeout=60s >/dev/null
privileged=$(dry_create 2>&1 <<YAML
apiVersion: apps/v1
kind: Deployment
metadata: { name: priv }
spec:
  selector: { matchLabels: { app: priv } }
  template:
    metadata: { labels: { app: priv } }
    spec:
      nodeSelector: { pathcreators.io/pool: teams }
      containers: [{ name: p, image: busybox, securityContext: { privileged: true } }]
YAML
)
echo "$privileged" | grep -qi 'violate PodSecurity "restricted' && ok "a privileged pod is flagged by Pod Security 'restricted' (pods are refused)" || bad "Pod Security" "$privileged"

section "Network isolation (HOST-03)"
ip_b=$(kubectl -n "$ns_b" get pod -l app.kubernetes.io/name=web -o jsonpath='{.items[0].status.podIP}')
ip_a=$(kubectl -n "$ns_a" get pod -l app.kubernetes.io/name=web -o jsonpath='{.items[0].status.podIP}')
node_ip=$(kubectl get node -l pathcreators.io/pool=system -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
team_node_ip=$(kubectl get node -l pathcreators.io/pool=teams -o jsonpath='{.items[0].status.addresses[?(@.type=="InternalIP")].address}')
blocked="timed out|refused|TimeoutError|unreachable"
expect_fail "$a cannot reach $b's Service" "$blocked" probe "$ns_a" "web.$ns_b.svc.cluster.local" 80
expect_fail "$a cannot reach $b's pod directly ($ip_b:8080)" "$blocked" probe "$ns_a" "$ip_b" 8080
expect_fail "$b cannot reach $a's pod directly ($ip_a:8080)" "$blocked" probe "$ns_b" "$ip_a" 8080
expect_fail "$a cannot reach the platform Postgres" "$blocked" probe "$ns_a" pathcreators-postgres.pathcreators-system.svc.cluster.local 5432
expect_fail "$a cannot reach the platform Redis" "$blocked" probe "$ns_a" pathcreators-redis.pathcreators-system.svc.cluster.local 6379
expect_fail "$a cannot reach the Kubernetes API Service" "$blocked" probe "$ns_a" kubernetes.default.svc.cluster.local 443
expect_fail "$a cannot reach the API server on the node ($node_ip:6443)" "$blocked" probe "$ns_a" "$node_ip" 6443
expect_fail "$a cannot reach the kubelet on its own node ($team_node_ip:10250)" "$blocked" probe "$ns_a" "$team_node_ip" 10250
expect_fail "$a cannot reach the cloud metadata address (169.254.169.254:80)" "$blocked" probe "$ns_a" 169.254.169.254 80
expect_ok "$a reaches the teams database server" probe "$ns_a" teams-postgres.pathcreators-teams-db.svc.cluster.local 5432
expect_ok "control: $b reaches its own Service (so 'refused' above is the policy)" probe "$ns_b" "web.$ns_b.svc.cluster.local" 80
image=$(kubectl -n "$ns_a" get deploy web -o jsonpath='{.spec.template.spec.containers[0].image}')
kubectl delete namespace pc-outsider --ignore-not-found --wait=true --timeout=120s >/dev/null
kubectl create namespace pc-outsider >/dev/null
kubectl -n pc-outsider run probe --image="$image" --restart=Never --command -- sleep 600 >/dev/null 2>&1
kubectl -n pc-outsider wait pod/probe --for=condition=Ready --timeout=90s >/dev/null
expect_fail "a pod outside team namespaces cannot reach the teams database" "$blocked" \
  kubectl -n pc-outsider exec probe -- python -c "import socket; socket.create_connection(('teams-postgres.pathcreators-teams-db.svc.cluster.local', 5432), timeout=3)"
expect_ok "control: without team policies the node's API server and kubelet answer (so the refusals above are the policy)" \
  kubectl -n pc-outsider exec probe -- python -c "import socket; [socket.create_connection((h, p), timeout=3) for h, p in (('$node_ip', 6443), ('$team_node_ip', 10250))]"

section "Per-team database (DATA-01, DATA-02, DATA-03)"
expect_ok "$a's app connects to its own database with the injected Secret" dbtry "$ns_a"
tls=$(pyapp "$ns_a" 'c = app.connect(); print(c.run("select ssl, version from pg_stat_ssl where pid = pg_backend_pid()")[0])' 2>&1)
echo "$tls" | grep -q "^\[True" && ok "the connection is TLS with certificate and hostname verified (sslmode=verify-full): $tls" || bad "TLS" "$tls"
expect_fail "plain-text connections are refused by the server" "no encryption" pyapp "$ns_a" 'app.connect(tls=False)'
db_ip=$(kubectl -n pathcreators-teams-db get svc teams-postgres -o jsonpath='{.spec.clusterIP}')
expect_fail "verify-full checks the hostname (connecting by IP fails)" "certificate verify failed|mismatch" pyapp "$ns_a" "app.connect(host='$db_ip')"
expect_fail "$a's credentials cannot open $b's database" "permission denied for database" dbtry "$ns_a" "$db_b"
expect_fail "$a's credentials cannot open the maintenance database" "permission denied for database" dbtry "$ns_a" postgres
expect_fail "connection limit: a 6th concurrent connection is refused" "too many connections for role" \
  pyapp "$ns_a" 'cs = [app.connect() for _ in range(6)]'
owner=$(kubectl -n pathcreators-teams-db exec teams-postgres-0 -- psql -qAtX -U teams_admin -d postgres -c "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = '$db_a'")
[ "$owner" = teams_admin ] && ok "the platform admin owns $db_a, not the team role" || bad "DB owner" "$owner"
pyapp "$ns_a" 'c = app.connect(); c.run("CREATE TABLE IF NOT EXISTS filler (id int, pad text)"); c.run("INSERT INTO filler SELECT g, repeat(md5(g::text), 40) FROM generate_series(1, 12000) g")' >/dev/null
size_kb=$(kubectl -n pathcreators-teams-db exec teams-postgres-0 -- psql -qAtX -U teams_admin -d postgres -c "SELECT pg_database_size('$db_a') / 1024")
set_limit() { kubectl annotate ns "$ns_a" --overwrite "pathcreators.io/db-limit-mb=$1" >/dev/null; }
set_limit $(( (size_kb * 10 / 11 + 1023) / 1024 ))   # just under the current size: 100-110 %
echo "  size check, $a's limit set just below its size ($size_kb KB):"
"$here/db-size-check.sh" | sed 's/^/        /'
page=$(curl_app "$host_a" 2>&1)
echo "$page" | grep -q "read-only transaction" && ok "over the limit, writes fail with a clear error  [cannot execute INSERT in a read-only transaction]" || bad "read-only at limit" "$page"
expect_ok "over the limit, reads still work" dbtry "$ns_a"
expect_fail "the team cannot lift the read-only setting (it does not own the database)" "must be owner of database" \
  pyapp "$ns_a" "c = app.connect(); c.run('SET default_transaction_read_only = off'); c.run('ALTER DATABASE $db_a RESET default_transaction_read_only')"
bypass=$(pyapp "$ns_a" 'c = app.connect(); c.run("SET default_transaction_read_only = off"); c.run("INSERT INTO filler VALUES (0, null)"); print("bypassed")' 2>&1)
echo "  INFO  a team can still switch read-only off inside its own session ($bypass): hence the hard stop at 120 %"
set_limit $(( size_kb * 10 / 13 / 1024 ))           # far under the size: >= 120 %
"$here/db-size-check.sh" | grep "$ns_a" | sed 's/^/        /'
expect_fail "far over the limit, the role is stopped (connection limit 0)" "too many connections for role" dbtry "$ns_a"
echo "  recovery without raising the limit: cleanup window, the team deletes, the platform compacts"
"$here/db-maintenance.sh" cleanup "$ns_a" 15 | sed 's/^/        /'
expect_ok "in the cleanup window the team can delete its data" pyapp "$ns_a" 'app.connect().run("DELETE FROM filler")'
"$here/db-maintenance.sh" compact "$ns_a" | sed 's/^/        /'
after=$("$here/db-maintenance.sh" end "$ns_a")
echo "$after" | sed 's/^/        /'
echo "$after" | grep "^$ns_a " | grep -Eq " (unlocked|ok)$" && ok "after compaction the database is under 80 % of the same limit and unlocked" || bad "recovery" "$after"
page=$(curl_app "$host_a" 2>&1)
echo "$page" | grep -q "Hello from $a" && ok "$a reads and writes again" || bad "unlock" "$page"
kubectl annotate ns "$ns_a" pathcreators.io/db-limit-mb- >/dev/null

section "Wildcard TLS route via the shared Gateway (HOST-02)"
page_a=$(curl_app "$host_a"); page_b=$(curl_app "$host_b")
echo "$page_a" | grep -q "database <code>$db_a</code>" && ok "https://$host_a:$https/ serves $a, reading its own DB (certificate verified)" || bad "page $a" "$page_a"
echo "$page_b" | grep -q "database <code>$db_b</code>" && ok "https://$host_b:$https/ serves $b, reading its own DB" || bad "page $b" "$page_b"
c1=$(curl_app "$host_a" | grep -o 'id=visits>[0-9]*' | cut -d'>' -f2); c2=$(curl_app "$host_a" | grep -o 'id=visits>[0-9]*' | cut -d'>' -f2)
[ "${c2:-0}" -gt "${c1:-0}" ] && ok "visit counter persists in the DB ($c1 -> $c2)" || bad "counter" "$c1 -> $c2"
cert=$(echo | openssl s_client -connect "127.0.0.1:$https" -servername "$host_a" 2>/dev/null | openssl x509 -noout -subject -issuer -ext subjectAltName 2>/dev/null | tr '\n' ' ')
echo "$cert" | grep -q "\*\.$event\.apps\.$PC_STAGING_DOMAIN" && ok "certificate: $(echo "$cert" | grep -o 'DNS:[^ ,]*'), $(echo "$cert" | grep -o 'issuer=.*CA')" || bad "certificate SAN" "$cert"
redirect=$(curl -sS -o /dev/null -w '%{http_code} %{redirect_url}' --resolve "$host_a:$PC_STAGING_HTTP_PORT:127.0.0.1" "http://$host_a:$PC_STAGING_HTTP_PORT/")
echo "$redirect" | grep -q "^301 https://$host_a:$https/" && ok "plain HTTP redirects to HTTPS ($redirect)" || bad "redirect" "$redirect"
kubectl apply -f - >/dev/null <<YAML
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata: { name: squat, namespace: pc-outsider }
spec:
  parentRefs: [{ kind: ListenerSet, namespace: pathcreators-gateway, name: apps-$event, sectionName: https }]
  hostnames: ["squat.$event.apps.$PC_STAGING_DOMAIN"]
  rules: [{ backendRefs: [{ name: none, port: 80 }] }]
YAML
sleep 3
st=$(kubectl -n pc-outsider get httproute squat -o jsonpath='{.status.parents[0].conditions[?(@.type=="Accepted")].status}/{.status.parents[0].conditions[?(@.type=="Accepted")].reason}')
[ "$st" = "False/NotAllowedByListeners" ] && ok "a route from an unlabelled namespace is refused by the apps listener ($st)" || bad "listener namespace filter" "$st"
kubectl delete namespace pc-outsider --wait=false >/dev/null
pyapp "$ns_a" 'app.connect().run("DROP TABLE IF EXISTS filler")' >/dev/null 2>&1

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
