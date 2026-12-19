#!/bin/bash
# =====================================================================
# 오라클 무료 서버(Ubuntu, ARM) 자동 설치 — 인스턴스 만들 때
# "고급 옵션 → 관리 → 초기화 스크립트(cloud-init)"에 통째로 붙여넣는다.
#
# 아래 한 줄만 내 값으로 바꾼다.
AUTH_TOKEN="여기에_접근_키"                # 24자 이상 아무 문자열(MCP 커넥터 주소에 들어감)
# 선택: 업로드 토큰 JSON(나중에 넣어도 됨). 비워 두면 렌더까지만 동작.
PUBLISHERS_JSON=''
BRANCH="main"
# =====================================================================
set -euxo pipefail
exec > /var/log/reels-setup.log 2>&1

# 1) 우분투 기본 방화벽(iptables)에서 80/443 열기 — 오라클 이미지는 22번만 열려 있다
iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
netfilter-persistent save || true

# 2) 메모리 여유용 스왑 4GB (렌더 중 메모리가 튀어도 죽지 않게)
if [ ! -f /swapfile ]; then
  fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# 3) Docker 설치 (첫 부팅 때 자동 업데이트가 apt를 잡고 있으면 풀릴 때까지 기다림)
while fuser /var/lib/dpkg/lock-frontend >/dev/null 2>&1; do sleep 5; done
for i in 1 2 3; do curl -fsSL https://get.docker.com | sh && break || sleep 30; done
usermod -aG docker ubuntu

# 4) 코드 받기 (공개 저장소)
cd /opt
git clone --depth 1 -b "$BRANCH" https://github.com/baebae-creator/interview-reels-mcp.git reels
chown -R ubuntu:ubuntu reels

# 5) 주소 만들기: 공인 IP → 1-2-3-4.sslip.io (도메인 구매 없이 HTTPS 인증서 발급 가능)
PUBLIC_IP=$(curl -fsS https://api.ipify.org)
DOMAIN="$(echo "$PUBLIC_IP" | tr . -).sslip.io"

# 6) 설정 파일(.env, 0600)
cd /opt/reels/deploy/oracle
umask 077
cat > .env <<ENV
DOMAIN=${DOMAIN}
INTERVIEW_REELS_AUTH_TOKEN=${AUTH_TOKEN}
INTERVIEW_REELS_PUBLISHERS_JSON=${PUBLISHERS_JSON}
ENV
mkdir -p data && chown -R 1000:1000 data

# 7) 실행 (재부팅해도 자동으로 다시 뜬다: restart: unless-stopped)
docker compose -f docker-compose.oracle.yml up -d --build

echo "DONE: https://${DOMAIN}/mcp?key=<AUTH_TOKEN>" | tee /opt/reels/CONNECTOR_URL.txt
