# Monster Sim: Aotearoa 🦖🇳🇿

Simulador de defensa civil de kaijus en Nueva Zelanda. Un solo archivo (`index.html`), sin instalar nada: HTML + JavaScript + canvas.

*A single-file NZ Civil Defence kaiju simulation. Open `index.html` in a browser to play.*

https://crisai2026.github.io/monster-sim-aotearoa/

## Cómo jugar

1. Abre `index.html` en Chrome o Safari (doble clic).
2. Elige una ciudad y un monstruo, ajusta el tiempo de aviso de evacuación.
3. Pulsa **Start Simulation** y usa los puntos de acción (AP) para colocar defensas haciendo clic en el mapa:
   - 🎯 Artillería: dispara al monstruo más cercano
   - 🚒 FENZ: apaga fuegos en 2 celdas
   - 🚁 Chopper: evacúa más rápido en ~4 celdas
   - 🧱 Seawall: frena la marea de Abismo y reduce daños

## Cómo agregar el video del trailer

El juego busca un archivo llamado **`trailer.mp4`** en la misma carpeta que `index.html`.

1. Entra al repo en GitHub y pulsa **Add file → Upload files**.
2. Arrastra tu video. **El nombre debe ser exactamente `trailer.mp4`** (en minúsculas).
3. Pulsa **Commit changes**.

Notas:
- Por el navegador, GitHub acepta archivos de hasta **25 MB**. Si tu video pesa más, comprímelo (por ejemplo con HandBrake) o súbelo con `git`, que acepta hasta 100 MB.
- Formato recomendado: MP4 con H.264.
- Si solo quieres probarlo en tu computador, no hace falta subirlo: usa el botón **Load Alternative Video File** de la pantalla de inicio.

## Publicarlo en la web (GitHub Pages)

1. En el repo: **Settings → Pages**.
2. En *Build and deployment*, elige **Deploy from a branch**, rama **main**, carpeta **/ (root)**, y guarda.
3. En uno o dos minutos el juego queda en `https://crisai2026.github.io/monster-sim-aotearoa/`.

## Mapas reales (Auckland)

Auckland usa datos abiertos reales: costa, relieve y calles (OpenStreetMap), edificios (LINZ), y población del censo 2023 (Stats NZ). A zoom alto se ven las huellas reales de cada edificio; el botón **🏘 Street** (o la tecla **S**) baja a nivel calle. El botón **📐 Select** (tecla **A**) marca un área —rectángulo o dibujo libre— y muestra cuántas casas, edificios, personas y autos hay dentro, en vivo durante el ataque. El tráfico usa la flota real de Auckland (1,69 millones de vehículos registrados, NZTA) y los autos se deslizan entre pasos en vez de saltar. En Auckland el tráfico es de verdad: de lejos las calles brillan de verde a rojo según el atasco y ves miles de autos; al acercarte cada auto es un auto (guarda distancia, frena, hace cola, choca y da la vuelta si la calle está destruida), y al evacuar se forman atascos hacia las salidas.

**Aeropuerto de Auckland:** pista, rodajes, plataformas, terminales, hangares y los puestos de estacionamiento reales (de OpenStreetMap), con aviones estacionados en las puertas y unos pocos que ruedan, despegan y aterrizan. También se ve la zona de ampliación con la pista nueva planificada. Solo en el mapa de Auckland.

Los scripts que preparan esos datos están en `pipeline/`. Se corren en este orden: `build_city.py`, `road_graph.py`, `house_slots.py` y `footprints.py` (y `airport.py` para el aeropuerto, a partir de una exportación de OpenStreetMap). Las otras ciudades siguen con su mapa de siempre hasta que se les haga el suyo.

Créditos de datos: © colaboradores de OpenStreetMap (ODbL), LINZ (CC BY 4.0), Stats NZ (CC BY 4.0).

## Ajustes rápidos (en `index.html`)

- `MONSTER_SCALE`: tamaño de los monstruos en el mapa (0.6 por defecto).
- Tabla `MONS`: vida, velocidad, poder y blindaje de cada monstruo.
- Tabla `CITIES`: población, resistencia de edificios y rutas de evacuación.

## Sonido

Todo el audio (efectos y música) se genera con código, no hay archivos de sonido. Los botones **Music** y **Sound** de la barra superior los apagan por separado.
