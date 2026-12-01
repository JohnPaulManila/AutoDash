$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
New-Item -ItemType Directory -Force -Path backups | Out-Null
docker compose exec -T postgres pg_dump -U autodash autodash | Set-Content -Encoding utf8 "backups/autodash-$stamp.sql"
Write-Output "Wrote backups/autodash-$stamp.sql"
