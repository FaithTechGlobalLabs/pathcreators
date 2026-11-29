#!/usr/bin/env bash
# Run the spike inside a throwaway KVM virtual machine instead of on the host's Docker.
#
#   spikes/E02.S3/cluster/vm.sh up        boot pc-e02s3-vm (Ubuntu 24.04 cloud image), install
#                                         Docker, copy the host's k3d/kubectl/helm/terraform/uv
#   spikes/E02.S3/cluster/vm.sh sync      copy this worktree (incl. .secrets/, dev-only values) in
#   spikes/E02.S3/cluster/vm.sh run CMD   run CMD in the worktree copy inside the VM (PC_E02S3_*
#                                         overrides from this shell are passed along)
#   spikes/E02.S3/cluster/vm.sh fetch     copy spikes/E02.S3/evidence/ back to the host
#   spikes/E02.S3/cluster/vm.sh tunnel    forward 127.0.0.1:59080-59083 on the host into the VM
#                                         (Kubernetes API, registry, gateway HTTP/HTTPS)
#   spikes/E02.S3/cluster/vm.sh all       up, sync, run spike.sh all, fetch, down
#   spikes/E02.S3/cluster/vm.sh ssh | status | down
#
# Why: k3d runs k3s as root in Docker, and every k3s node and pod costs inotify instances of
# the host's root user (fs.inotify.max_user_instances, 128 by default). On a busy shared host
# the limit is already used up and k3s dies at start with "too many open files". A VM has its
# own kernel and limits, and nothing on the host has to change. On a normal machine, run
# spike.sh directly.
#
# Everything binds to 127.0.0.1. The VM, its disk, its key and its per-boot known_hosts live
# in .run/e02s3/vm/ (git-ignored); "down" deletes all of it except the base image.
set -Eeuo pipefail

here=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=env.sh
. "$here/env.sh"

vm_dir="$SPIKE_RUN/vm"
name=pc-e02s3-vm
ssh_port=${PC_E02S3_VM_SSH_PORT:-59085}
cpus=${PC_E02S3_VM_CPUS:-8}
mem=${PC_E02S3_VM_MEM_MB:-12288}
disk_size=${PC_E02S3_VM_DISK:-40G}
image_url=https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img
remote_dir=/home/pc/pc
tunnel_ports=("$PC_E02S3_API_PORT" "$PC_E02S3_REGISTRY_PORT" "$PC_E02S3_HTTP_PORT" "$PC_E02S3_HTTPS_PORT")

mkdir -p "$vm_dir"
key="$vm_dir/id_ed25519"
known_hosts="$vm_dir/known_hosts"   # per boot: a new VM has a new host key; deleted on down
ssh_opts=(-i "$key" -p "$ssh_port" -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$known_hosts"
  -o LogLevel=ERROR -o ConnectTimeout=5)
scp_opts=(-q -i "$key" -P "$ssh_port" -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$known_hosts"
  -o LogLevel=ERROR)
vssh() { ssh "${ssh_opts[@]}" pc@127.0.0.1 "$@"; }

running() { [ -f "$vm_dir/vm.pid" ] && kill -0 "$(cat "$vm_dir/vm.pid")" 2>/dev/null; }
port_free() { ! ss -ltnH 2>/dev/null | awk '{print $4}' | grep -Eq "(^|[:.])$1\$"; }

destroy() {
  # Power off (or kill) the VM and delete everything but the base image.
  untunnel
  if running; then
    vssh "rm -rf $remote_dir/.secrets; sudo poweroff" 2>/dev/null || true
    for _ in $(seq 1 30); do running || break; sleep 1; done
    # qemu removes its pidfile on exit, so this can race with a clean poweroff.
    if running; then kill "$(cat "$vm_dir/vm.pid" 2>/dev/null)" 2>/dev/null || true; fi
  fi
  rm -f "$vm_dir/vm.pid" "$vm_dir/disk.qcow2" "$vm_dir/seed.iso" "$vm_dir/user-data" "$vm_dir/meta-data" \
    "$known_hosts" "$key" "$key.pub" "$vm_dir/serial.log"
}

boot() {
  if running; then echo "$name is already running."; return; fi
  port_free "$ssh_port" || { echo "port $ssh_port is in use" >&2; exit 1; }
  # From here on, a failure tears the half-built VM down again.
  trap 'echo "boot failed; removing $name" >&2; destroy' ERR
  rm -f "$known_hosts"
  [ -f "$key" ] || ssh-keygen -q -t ed25519 -N "" -C "$name" -f "$key"
  if [ ! -f "$vm_dir/noble-base.img" ]; then
    echo "Downloading the Ubuntu 24.04 cloud image..."
    curl -fsSL -o "$vm_dir/noble-base.img.part" "$image_url"
    mv "$vm_dir/noble-base.img.part" "$vm_dir/noble-base.img"
  fi
  rm -f "$vm_dir/disk.qcow2"
  qemu-img create -q -f qcow2 -b "$vm_dir/noble-base.img" -F qcow2 "$vm_dir/disk.qcow2" "$disk_size"
  cat >"$vm_dir/user-data" <<EOF
#cloud-config
hostname: $name
users:
  - name: pc
    shell: /bin/bash
    sudo: ALL=(ALL) NOPASSWD:ALL
    groups: [docker]
    ssh_authorized_keys: ["$(cat "$key.pub")"]
ssh_pwauth: false
package_update: true
packages: [docker.io, jq, gettext-base, postgresql-client, rsync, git, python3-venv]
write_files:
  - path: /etc/sysctl.d/90-pc-inotify.conf
    content: |
      fs.inotify.max_user_instances = 1024
      fs.inotify.max_user_watches = 524288
runcmd:
  - [sysctl, --system]
  - [usermod, -aG, docker, pc]
  - [systemctl, enable, --now, docker]
EOF
  printf 'instance-id: %s\nlocal-hostname: %s\n' "$name-$(date +%s)" "$name" >"$vm_dir/meta-data"
  xorriso -as mkisofs -quiet -volid cidata -joliet -rock -o "$vm_dir/seed.iso" "$vm_dir/user-data" "$vm_dir/meta-data" 2>/dev/null
  qemu-system-x86_64 -name "$name" -machine q35,accel=kvm -cpu host -smp "$cpus" -m "$mem" \
    -drive "file=$vm_dir/disk.qcow2,if=virtio" \
    -drive "file=$vm_dir/seed.iso,if=virtio,format=raw,readonly=on" \
    -netdev "user,id=n0,hostfwd=tcp:127.0.0.1:${ssh_port}-:22" -device virtio-net-pci,netdev=n0 \
    -display none -serial "file:$vm_dir/serial.log" -daemonize -pidfile "$vm_dir/vm.pid"
  echo "Waiting for $name to boot..."
  local up=no
  for _ in $(seq 1 120); do if vssh true 2>/dev/null; then up=yes; break; fi; sleep 2; done
  [ "$up" = yes ] || { echo "$name did not answer on ssh" >&2; false; }
  vssh 'cloud-init status --wait >/dev/null; sudo sysctl -n fs.inotify.max_user_instances'
  # Same tool versions as the host: copy the binaries rather than download others.
  for bin in k3d kubectl helm terraform uv; do
    scp "${scp_opts[@]}" "$(command -v "$bin")" "pc@127.0.0.1:/tmp/$bin"
  done
  vssh 'sudo install -m 0755 /tmp/k3d /tmp/kubectl /tmp/helm /tmp/terraform /tmp/uv /usr/local/bin/ && docker info --format "docker {{.ServerVersion}}"'
  trap - ERR
  echo "$name is up (ssh port $ssh_port)."
}

sync_tree() {
  rsync -a --delete -e "ssh ${ssh_opts[*]}" \
    --exclude .git --exclude node_modules --exclude .venv --exclude .terraform --exclude '.run/' \
    --exclude frontend --exclude cli --exclude '__pycache__' \
    "$repo_root/" "pc@127.0.0.1:$remote_dir/"
}

# The PC_E02S3_* overrides of this shell, as "env K=V ..." for the remote command.
remote_env() {
  local out="env" var
  while IFS= read -r var; do out+=" $(printf '%q' "$var=${!var}")"; done < <(compgen -e | grep '^PC_E02S3_' || true)
  echo "$out"
}

tunnel() {
  local sock="$vm_dir/tunnel.sock" p
  if [ -S "$sock" ] && ssh -S "$sock" -O check pc@127.0.0.1 2>/dev/null; then
    echo "tunnel already open"
  else
    for p in "${tunnel_ports[@]}"; do
      port_free "$p" || { echo "port $p is in use on the host; not opening the tunnel" >&2; exit 1; }
    done
    ssh "${ssh_opts[@]}" -o ExitOnForwardFailure=yes -f -N -M -S "$sock" \
      -L "127.0.0.1:$PC_E02S3_API_PORT:127.0.0.1:$PC_E02S3_API_PORT" \
      -L "127.0.0.1:$PC_E02S3_REGISTRY_PORT:127.0.0.1:$PC_E02S3_REGISTRY_PORT" \
      -L "127.0.0.1:$PC_E02S3_HTTP_PORT:127.0.0.1:$PC_E02S3_HTTP_PORT" \
      -L "127.0.0.1:$PC_E02S3_HTTPS_PORT:127.0.0.1:$PC_E02S3_HTTPS_PORT" \
      pc@127.0.0.1
  fi
  # The VM's kubeconfig, for kubectl on the host through the tunnel. Written to a temp file
  # and moved into place only when complete, so a failure never leaves a truncated file.
  local tmp
  tmp=$(mktemp "$PC_STAGING_KUBECONFIG.XXXXXX")
  if vssh "cat $remote_dir/.run/k3d-$PC_STAGING_CLUSTER.kubeconfig" >"$tmp" 2>/dev/null && [ -s "$tmp" ]; then
    chmod 600 "$tmp" && mv -f "$tmp" "$PC_STAGING_KUBECONFIG"
    echo "Tunnel open: 127.0.0.1:${tunnel_ports[0]}-${tunnel_ports[3]} -> $name. KUBECONFIG=$PC_STAGING_KUBECONFIG"
  else
    rm -f "$tmp"
    echo "Tunnel open, but the VM has no cluster kubeconfig yet (run spike.sh up in the VM)." >&2
  fi
}

untunnel() {
  local sock="$vm_dir/tunnel.sock"
  if [ -S "$sock" ]; then ssh -S "$sock" -O exit pc@127.0.0.1 2>/dev/null || true; fi
  rm -f "$sock"
}

case "${1:-}" in
  up) boot ;;
  sync) sync_tree ;;
  run) shift; sync_tree; vssh "cd $remote_dir && $(remote_env) $*" ;;
  fetch)
    rsync -a -e "ssh ${ssh_opts[*]}" "pc@127.0.0.1:$remote_dir/spikes/E02.S3/evidence/" "$spike_dir/evidence/"
    ;;
  tunnel) tunnel ;;
  ssh) shift; vssh "$@" ;;
  status) if running; then echo "$name running (pid $(cat "$vm_dir/vm.pid"))"; else echo "$name not running"; fi ;;
  down) destroy; echo "$name is down (the base image stays in $vm_dir)." ;;
  all)
    # On any failure: keep whatever evidence exists, then tear the VM down.
    trap 'echo "failed; tearing $name down" >&2; "$0" fetch 2>/dev/null || true; destroy' EXIT
    boot
    "$0" run spikes/E02.S3/cluster/spike.sh all
    "$0" fetch
    trap - EXIT
    destroy
    echo "$name is down."
    ;;
  *) sed -n '2,23p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
