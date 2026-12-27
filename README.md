# AVIA Social 0.3

Gestión social autohospedada, derivada de [BrightBean Studio](https://github.com/brightbeanxyz/brightbean-studio), bajo **AGPL-3.0**. Marcas independientes, editor, calendario, aprobaciones y API, con identidad versionada desde repositorios privados de GitHub.

Consulta la guía [Conectar Facebook e Instagram](docs/META-SETUP.md), las [novedades de 0.3](docs/RELEASE-0.3.md) y el historial [0.2](docs/RELEASE-0.2.md). No incluye credenciales, logos ni documentos privados del AVIA Brand System; el envío real está desactivado por defecto (`AVIA_PUBLISH_ENABLED`).

## Qué funciona hoy

**Redes soportadas (8):** Facebook (Páginas), Instagram (cuentas profesionales, conectadas **a través de su Página de Facebook**), YouTube, LinkedIn personal, LinkedIn empresa, X, Reddit y TikTok. Se eliminaron Instagram con Unified Login, Instagram Direct, Pinterest, Threads, Bluesky, Google Business, Mastodon y DEV.to. Cada cuenta de Instagram necesita su propia Página de Facebook vinculada.

| Función | Qué hace |
|---|---|
| Publicar y programar | Editor, calendario, borradores, variantes por cuenta, aprobaciones, publicación en lote con reintentos |
| **Difundir** | Una publicación a varias redes a la vez, adaptada a cada una |
| **Piloto automático** | Programa y publica contenido recurrente según reglas |
| **Automatización** | Reglas por palabra clave sobre comentarios y mensajes |
| **Respuestas automáticas / flujos** | Palabra clave personalizada (comentario o DM) → respuesta pública, DM privado y **video o imagen adjuntos**; varias versiones del texto, etiquetas y encadenado de pasos (comentario → DM → la persona responde otra palabra → siguiente DM con el video) dentro de la ventana de Meta |
| **DM privado a comentaristas** | Responde por mensaje privado al comentario (una vez por comentario, hasta 7 días, límite de Meta) |
| **Etiquetas de contactos** | Segmenta a quienes escriben y filtra la bandeja |
| **Clips de YouTube** | Descarga y recorta clips (`yt-dlp`) para reutilizarlos como publicaciones |
| Bandeja social | Comentarios, menciones y mensajes de Facebook, Instagram, YouTube y otras en un solo lugar |
| Analítica | Métricas por cuenta y por publicación en las redes que exponen API |
| Multi-marca | Varias marcas en workspaces separados, identidad versionada desde GitHub |
| API y MCP | `/api/v1/docs`, claves por workspace con permisos y herramientas MCP para agentes |

**Estado de validación, sin adornos**

- Verificado en producción: conexión OAuth de Facebook (Páginas), Instagram por Página y YouTube (varios canales por marca, sin duplicados).
- Cubierto por pruebas automáticas (2736): publicación, reintentos, bandeja, respuestas, DM privado, etiquetas, analítica, API y migraciones. Las llamadas reales a Meta no se pueden ejercitar desde CI.
- Límites de Meta que no se pueden sortear: un primer DM a un seguidor no está permitido en Instagram; los mensajes solo salen dentro de la ventana de 24 h (7 días con la etiqueta `HUMAN_AGENT`); Messenger requiere el permiso `pages_messaging` aprobado por Meta.
- TikTok necesita su app y auditoría propias antes de publicar en público. X y Reddit requieren sus propias credenciales.
- No incluye: flujos conversacionales tipo ManyChat, difusiones masivas ni WhatsApp.

## Distribución autohospedada

Cada persona u organización instala AVIA Social en su propio Docker y controla sus datos, usuarios, credenciales y respaldos. No necesita infraestructura del mantenedor ni acceso a los repositorios privados de AVIA para iniciar la aplicación con el tema neutral.

Las conexiones sociales requieren las aplicaciones OAuth y permisos de cada instalación. GitHub es opcional: cada instalación puede vincular explícitamente su propio repositorio de identidad con credenciales de lectura. Las tres fuentes privadas AVIA siguen siendo exclusivas de sus marcas y no son necesarias para arrancar.

El objetivo de una versión estable es permitir instalación limpia y actualizaciones verificadas sin recrear datos ni conexiones. Consulte las condiciones de aceptación antes de usar cuentas reales.

## Instalación

Requisitos: Git, Docker Engine/Desktop y Docker Compose v2; shell POSIX para el instalador (macOS/Linux/WSL). La ruta manual requiere Python 3. Reserve inicialmente 4 GB de RAM y 5 GB de disco; mida el consumo antes de alojar junto a otros servicios. Construcción inicial requiere internet.

```sh
git clone https://github.com/joacoAviles/avia-social.git
cd avia-social
sh scripts/install.sh
```

Abra **http://localhost:8088/** e introduzca el código de un solo uso mostrado por el instalador. Cree el administrador, nombre su marca y configure las conexiones desde el onboarding. Puede omitir conexiones y empezar con borradores. [Guía de primer inicio, instalación manual y recuperación de un inicio interrumpido](docs/ONBOARDING.md).


El alta pública permanece cerrada. Para instalaciones existentes se conservan usuarios y datos; use **Guía de inicio y conexiones** al pie de la interfaz. El correo saliente está desactivado por defecto; las invitaciones y recuperación por correo necesitan configuración del administrador.

```sh
docker compose ps
docker compose logs --tail=80 app worker migrate
curl -fsS http://localhost:8088/health/
```

PostgreSQL no publica puertos. La interfaz solo escucha en loopback. Los datos sobreviven a `docker compose down`; **no use `down -v` si quiere conservarlos**. El trabajador realiza las tareas internas heredadas; no conecte cuentas reales hasta revisar sus tareas de sincronización y permisos.

## Dominio HTTPS para Meta y otras conexiones

Incluye un módulo opcional de **Cloudflare Tunnel** para usar `social.tudominio.cl` en tu propia instalación. [Configurar dominio, túnel y retornos OAuth paso a paso](docs/CLOUDFLARE.md). Conserva usuarios, datos y credenciales.

## Actualizaciones e instalación definitiva

Antes de conectar cuentas reales, revise la [auditoría previa a instalación](docs/PREINSTALL_AUDIT.md) y el [procedimiento de actualización](docs/UPGRADES.md). Los datos son persistentes, pero todavía falta validar respaldo integral, actualización entre releases y recuperación en el destino definitivo.

## Identidad privada

Un repositorio puede contener **varias marcas**, una por carpeta. Cada carpeta es una fuente independiente vinculada a su propio workspace, con su catálogo, revisiones y aprobación. Para las marcas AVIA la fuente es el repositorio privado `joacoAviles/Avia-Brands`:

```text
Avia-Brands/
  brands.yaml                      # índice: schema_version 1 + lista de carpetas
  brands/avia-rockets/brand/brand.yaml
  brands/avia-rockets/assets/...
  brands/joaco-avia/brand/brand.yaml
  brands/acelerados/brand/brand.yaml
```

Al vincular un repositorio con `brands.yaml`, el formulario pide la carpeta de la marca (por ejemplo `brands/avia-rockets`). Una marca solo cataloga `<carpeta>/brand/` y `<carpeta>/assets/`: nunca ve archivos de otra marca, y la misma carpeta no puede asignarse a dos workspaces. Los repositorios de una sola marca (con `brand/brand.yaml` en la raíz) también funcionan.

`avia_bootstrap` crea los tres workspaces AVIA apuntando a las carpetas de Avia-Brands. Cree en GitHub un token fine-grained con **Contents: Read-only**, acceso exclusivo a ese repositorio y vencimiento. No use el token general de su cuenta. Guárdelo localmente en:

```text
secrets/Avia-Brands.token
```

El directorio se monta en modo lectura, no se incorpora a Git ni a la imagen Docker. En Linux los archivos deben ser legibles por UID 10001 del contenedor; por ejemplo propietario `10001`, archivo `0400`, directorio `0500`. Mantenga copias y permisos bajo control del administrador. El programa solo realiza GET a `api.github.com`, no ejecuta código del repositorio y no sigue redirecciones. La limitación de privilegios del token debe configurarse en GitHub; el programa no puede reducir los privilegios de un token mal emitido.

```sh
docker compose exec app python manage.py avia_sync_brands
# una sola marca:
docker compose exec app python manage.py avia_sync_brands --repository joacoAviles/Avia-Brands --path brands/avia-rockets
```

Se lee la rama configurada (predeterminada del repositorio al vincularlo; `main` en fuentes AVIA heredadas) una vez y se fija el commit SHA completo. Se cataloga `brand/` y `assets/` de la carpeta de la marca, excluyendo archivos ocultos, symlinks, submódulos y archivos mayores de 5 MiB. `brand/brand.yaml` debe usar `schema_version: 1` y contener `brand.name`. Los colores del workspace salen de `visual.colors.primary` y `visual.colors.secondary` (hex o nombre de una clave de `visual.colors.values`); sin ellos se usan `values.primary`/`values.secondary`. Un cambio crea una revisión **pendiente**; el propietario o rol con `manage_workspace_settings` aprueba/rechaza en la interfaz. Los borradores de identidad no reemplazan la versión activa. Revisiones ya decididas no se reescriben. Para volver a una identidad anterior, revierta en GitHub y sincronice el nuevo commit.

La identidad aprobada gobierna nombre y colores del workspace; tipografías, estilo y catálogo se consultan en el panel. No se descargan ni sirven fuentes privadas automáticamente. Recursos aprobados se descargan autenticados y por SHA, con `no-store`; **no se copian automáticamente a la biblioteca pública de medios**. No se inventan logos o campos TBD. Los datos sincronizados se guardan únicamente en su PostgreSQL privado.

## Funciones y límites

| Área | Estado |
|---|---|
| Marcas y usuarios | Workspaces separados, roles heredados, fuentes GitHub únicas, auditoría de revisión |
| Identidad | Catálogo por commit, aprobación humana, descarga privada, nombre/colores desde fuente aprobada |
| Editor y calendario | Código heredado: borradores, medios, variantes por cuenta, aprobaciones, programación y vistas de calendario |
| Redes sociales | Facebook, Instagram (por Página), YouTube, LinkedIn, X, Reddit y TikTok; necesitan apps OAuth, permisos y prueba por plataforma (ver «Qué funciona hoy») |
| API | API heredada `/api/v1/docs`; claves por workspace y permisos; lectura privada `/api/v1/brand/` |
| Webhooks | GitHub HMAC entrante con deduplicación; eventos de revisión salientes firmados mediante outbox |
| Rundeck | Job importable desactivado para sincronizar; no se modificó ningún servidor Rundeck |
| n8n | Perfil Compose opcional y guía; sin workflows activos ni integración real validada |
| ChatbotX | Contrato de extensión futuro; no instalado ni conectado |

Fuera de alcance: flujos conversacionales tipo ManyChat, difusiones masivas, WhatsApp, campañas de correo, IA/Whisper, CRM, SSO corporativo y plugins ejecutables arbitrarios.

Para habilitar publicaciones, valide primero OAuth, cuenta de prueba, permisos, límites y aprobación editorial. Después cambie `AVIA_PUBLISH_ENABLED=true` y recree app/worker. La seguridad de envíos depende también de los permisos del workspace y de la plataforma. La opción no es un interruptor general de toda salida de red: las cuentas conectadas pueden iniciar sincronizaciones heredadas.

## API, webhooks y automatización

Cree API keys desde Organization → API Keys con el mínimo alcance. La emisión heredada exige al menos una cuenta conectada en la allowlist y la API exige HTTPS para bearer; el arranque local HTTP sirve para la interfaz, no habilita automáticamente integraciones API externas. `/api/v1/me/` permite verificar alcance; `/api/v1/brand/` exige `manage_workspace_settings` y devuelve solo la marca de la clave, con identidad aprobada. No inserte tokens en URLs ni archivos de workflow.

GitHub: configure `AVIA_GITHUB_WEBHOOK_SECRET` y `POST /brand-system/webhooks/github/` detrás de HTTPS. Se aceptan eventos push a la rama configurada con firma SHA-256 y delivery UUID; solo registran `sync_requested`. Ejecute `avia_sync_brands` desde Rundeck para sincronización periódica. **El webhook no aprueba ni publica.**

Salida: configure `AVIA_OUTBOUND_WEBHOOK_URL` (HTTPS público controlado por usted) y `AVIA_OUTBOUND_WEBHOOK_SECRET`; ejecute:

```sh
docker compose exec app python manage.py avia_deliver_events
```

Se transmiten únicamente ID de evento, tipo, workspace y revisión; no identidad ni recursos. Firma `X-Avia-Signature-256` sobre el cuerpo exacto e `Idempotency-Key` estable. Hasta cinco intentos, uno por ejecución. El receptor debe deduplicar: puede recibir un evento otra vez si se interrumpe la conexión después de aceptarlo. No habilitado por defecto. Restrinja salida de red al receptor mediante firewall si lo expone a terceros.

Documentación: [auditoría y decisión de base](docs/UPSTREAM_AUDIT.md), [operación y seguridad](docs/OPERATIONS.md), [verificación](docs/VERIFICATION.md), [Rundeck](integrations/rundeck/brand-sync.yaml), [n8n](integrations/n8n/README.md), [ChatbotX](integrations/chatbotx/README.md).

## Desarrollo y licencia

Las dependencias Python están fijadas en `requirements.lock`; frontend usa `npm ci`. Las imágenes tienen versiones explícitas, no `latest`; las actualizaciones de seguridad requieren revisar y regenerar el lock. No se promete reproducibilidad bit a bit de paquetes del sistema operativo.

```sh
sh scripts/test.sh
```

Para pruebas use una instalación desechable o CI. El script obtiene la contraseña del entorno del contenedor sin imprimirla. No pruebe sobre una instalación productiva.

Conserve [LICENSE](LICENSE), [NOTICE](NOTICE) y los avisos originales. La interfaz ofrece el código fuente; al desplegar cambios debe ofrecer el código correspondiente a la versión que ejecuta. Los activos privados de marca no están licenciados ni distribuidos como parte de este código. [README original](UPSTREAM_README.md), solo como referencia del upstream; para instalar AVIA prevalece este documento.

## Apariencia AVIA

La interfaz usa componentes compartidos y una identidad corporativa cargada en ejecución desde el repositorio privado de Avia Rockets. Consulte [configuración de apariencia](docs/BRANDING.md). El clon público usa una apariencia neutra hasta disponer de una instantánea local o revisión aprobada; no distribuye los recursos privados.
