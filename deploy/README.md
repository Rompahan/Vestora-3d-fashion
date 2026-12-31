# Vestora · развёртывание на Linux VPS

Описание включает все компоненты приложения и защищённый staging для демонстраций. Production-домен подключается после выбора VPS и DNS-имени.

## Требования к серверу

- Linux x86_64 или ARM64 (например Ubuntu LTS), Docker Engine и Compose v2.
- Начальная конфигурация для тестирования: 4 vCPU, 8 ГБ RAM, 40 ГБ и более дискового пространства. Фактическую производительность и расход диска измеряем при нагрузочном тесте. GPU не требуется для текущего сценария Blender.
- Для HTTPS: домен с A/AAAA-записью на сервер и доступные порты TCP 80 и 443. UDP 443 опционален для HTTP/3. Backend слушает интерфейс loopback на хосте; внешний трафик проходит через Caddy.
- Для x86_64 образ использует Blender 4.5.13 из официального архива, для ARM64 — пакет Blender 4.3.2 из Debian Trixie. Сборка проверяет SHA256 архива x86_64 и расширения MPFB 2.0.18. Сборка автоматически включает MPFB в отдельном профиле Blender внутри контейнера.

## Локальный запуск образа

```bash
docker compose up --build -d --wait
```

Frontend и Backend доступны по одному адресу `http://127.0.0.1:8080/app`. На ARM64 выполните `VESTORA_PLATFORM=linux/arm64 docker compose up --build -d --wait` для нативного запуска. Изменить локальный порт можно через `VESTORA_PORT`.

## Oracle Cloud Always Free на ARM64

1. В домашнем регионе проверьте [квоты Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) и уже занятые ресурсы. Выберите VM.Standard.A1.Flex, Ubuntu 24.04 LTS ARM64, 2 OCPU, 12 ГБ RAM и загрузочный диск 50 ГБ при наличии свободной квоты. Используйте только Always Free с нулевой стоимостью, без платных опций и временных кредитов. При отсутствии ёмкости попробуйте другую зону доступности в том же регионе или повторите позже.
2. Добавьте публичный SSH-ключ. Разрешите TCP 22 только со своего IP, TCP 80 и 443 для Caddy в правилах сети OCI и на хосте. Оставьте 8080 закрытым для внешнего трафика. Создайте A-запись поддомена на публичный IPv4 машины. Добавляйте AAAA только при рабочем IPv6.
3. Проверьте `uname -m` (ожидается `aarch64`). В инструкции ниже задайте `VESTORA_PLATFORM=linux/arm64` в `.env.deploy` до запуска Compose. На этой архитектуре Blender работает без эмуляции.
4. После запуска проверьте локальный сценарий и внешний доступ. Команда `curl -sS -o /dev/null -w '%{http_code}' https://YOUR_DOMAIN/app` должна вернуть 401. Повторите с `-u preview` для интерактивного ввода пароля и проверьте ответ 200. Замените YOUR_DOMAIN и имя пользователя своими значениями.

Oracle может освободить простаивающую VM. Храните закрытую резервную копию вне VPS.

## Запуск на VPS

1. Установите Docker Engine и Compose v2 согласно [официальной инструкции](https://docs.docker.com/engine/install/ubuntu/). Подключите выбранный домен через DNS.
2. Клонируйте Vestora из GitHub и переключитесь на прошедший проверку коммит. После слияния инфраструктурного PR используйте `main`.
3. Создайте защищённый файл окружения на самом сервере.

```bash
umask 077
cp deploy/env.example .env.deploy
# Создайте bcrypt-хэш пароля для доступа к закрытому staging.
docker run --rm -it caddy:2.10-alpine caddy hash-password
```

В `.env.deploy` заполните домен, имя пользователя и хэш пароля. Для значения хэша используйте одинарные кавычки, как в образце. При наличии ключа Gemini настройте `GEMINI_API_KEY` в этом же файле. Секреты находятся на VPS.

```bash
docker compose --env-file .env.deploy -f compose.yaml -f compose.prod.yaml up --build -d --wait
```

Caddy выпускает HTTPS-сертификат для настроенного DNS-имени. Все страницы, API и модели доступны после Basic Auth; это режим закрытого MVP/staging с общей учётной записью команды. Для публичного многопользовательского запуска потребуется индивидуальная авторизация и правила работы с персональными мерками.

## Проверка

```bash
curl --fail http://127.0.0.1:8080/api/ready
python3 deploy/smoke_test.py --url http://127.0.0.1:8080
```

Smoke-тест использует синтетические измерения, очередь Body Engine и примерки, локальную интерпретацию дизайна при отключённом Gemini, Blender Cloth, GLB и архив Tech Pack. Для проверки по SSH можно воспользоваться локальным портом сервера.

## Очередь и данные

- Browser отправляет тело и примерку на `/api/jobs/body` и `/api/jobs/fit`; ответ HTTP 202 содержит ID задачи. `/api/jobs/{id}` показывает `queued`, `running`, `succeeded` или `failed`.
- Один процесс Uvicorn, один последовательный Blender worker на volume. Старые синхронные endpoints используют ту же очередь. По умолчанию до 16 ожидающих и выполняемых задач суммарно. При заполнении Backend возвращает HTTP 429.
- SQLite сохраняет ожидающие задачи и результаты. После аварийного перезапуска задача в статусе `running` помечается как прерванная и может быть запущена повторно. Завершённые результаты доступны для скачивания.
- Docker volume `vestora-data` содержит `/data/generated` (GLB) и `/data/generated_records` (приватные метаданные и SQLite). Модели и записи не удаляются автоматически. Мониторьте остаток места и согласуйте правила хранения мерок и архивов перед публичным запуском.
- `VESTORA_BLENDER_THREADS`, `VESTORA_CPUS`, `VESTORA_MEMORY_LIMIT`, `VESTORA_GENERATION_TIMEOUT`, `VESTORA_MAX_JOBS` настраиваются через файл окружения.

## Обновление и резервное копирование

После проверки коммита и создания резервной копии:

```bash
git pull --ff-only
docker compose --env-file .env.deploy -f compose.yaml -f compose.prod.yaml up --build -d --wait
```

Для согласованной резервной копии volume остановите приложение на время снимка (дождитесь завершения активной задачи):

```bash
docker compose --env-file .env.deploy stop app
docker compose --env-file .env.deploy run -T --rm --no-deps --entrypoint tar app -C /data -czf - generated generated_records > vestora-backup.tar.gz
docker compose --env-file .env.deploy -f compose.yaml -f compose.prod.yaml up -d --wait
```

Храните резервную копию в закрытом хранилище. Volume сохраняется при обычном обновлении и перезапуске. Для отката используйте предыдущий проверенный коммит и тот же volume.

GitHub Actions на PR и `main` собирает Docker-образ с реальными зависимостями, запускает стек, выполняет интеграционные тесты и повторно запрашивает GLB/Tech Pack после рестарта контейнера. Публичный VPS подключается отдельно после предоставления доступа и домена.
