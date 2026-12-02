# Guion del demo en español

Este documento es un **guion de exposición** para un demo de **10 a 12 minutos** de ScrAIFall.
No está escrito como documentación técnica general. Está pensado para hablar en vivo, con frases cortas y una progresión clara.

La idea central del demo es esta:

> ScrAIFall es un sistema local de recuperación para Magic: The Gathering que soporta búsqueda textual exacta, búsqueda semántica por concepto y búsqueda semántica sobre arte, todo sobre un mismo backend local y expuesto por varias interfaces.

---

## 1. Apertura — 1 minuto

### Qué mostrar

- página principal
- o `README.md`
- o el inicio de `docs/architecture.md`

### Qué decir

> Nuestro proyecto se llama ScrAIFall. La idea fue construir un sistema local para buscar cartas de Magic de varias maneras. La primera es búsqueda textual exacta, por ejemplo por nombre o por texto Oracle. La segunda es búsqueda semántica por concepto, por ejemplo consultas como “blink creatures” o “good mana dorks”. Y la tercera, que es la parte más distinta, es búsqueda por arte usando un corpus local de imágenes cacheadas.

> Lo importante para esta presentación no es solo la interfaz web. Lo importante es la arquitectura. El mismo backend de recuperación se reutiliza desde notebooks, desde la CLI, desde la web y también desde un servidor MCP que Codex puede usar como herramienta.

### Idea que debe quedar clara

- no es solo una página web
- es un sistema de recuperación con varias interfaces

### Limitación actual / mejora futura

- **Limitación actual:** la apertura puede sonar más ambiciosa que el demo real.
- **Mejora futura:** abrir con un caso concreto y usar el resto del tiempo para mostrar cómo la arquitectura soporta ese caso en varias interfaces.

### Frase de transición

> Entonces, antes de mostrar búsquedas, conviene ver cómo está organizado el sistema.

---

## 2. Arquitectura y codebase — 2 minutos

### Qué mostrar

- `docs/architecture.md`
- luego, muy rápido:
  - `/Users/daniels/git/scraifall/src/mtg_card_intel/retrieval.py`
  - `/Users/daniels/git/scraifall/src/mtg_card_intel/cli.py`
  - `/Users/daniels/git/scraifall/src/mtg_card_intel/mcp_server.py`

### Qué decir

> La arquitectura separa tres tipos de datos. Primero, la metadata de cartas vive en SQLite. Segundo, las imágenes se guardan en disco local. Tercero, los embeddings de texto e imagen viven en ChromaDB. Esa separación es deliberada. Evita mezclar binarios con metadata relacional y hace más simple reutilizar cada capa.

> La pieza central está en la capa de recuperación. Ahí vive la lógica de búsqueda. Eso significa que la web y el servidor MCP no implementan motores distintos. Ambos llaman a las mismas funciones locales de recuperación.

> Desde el punto de vista de arquitectura, esa es la decisión principal del proyecto: un backend de recuperación, varias superficies encima.

### Qué remarcar

- `retrieval.py` concentra la lógica principal
- `cli.py` resuelve setup y estado local
- `mcp_server.py` expone herramientas para Codex
- la web es una capa delgada sobre el backend

### Limitación actual / mejora futura

- **Limitación actual:** la separación entre SQLite, imágenes y ChromaDB es clara, pero también obliga a coordinar bien el estado entre capas.
- **Mejora futura:** hacer más explícito el control de frescura, reconstrucción e inventario de corpus para cada índice.

### Frase de transición

> Con esa idea clara, ahora sí podemos ver las interfaces.

---

## 3. Demo web: búsqueda textual — 2 minutos

Ir a `/search`.

### Parte A — búsqueda literal

#### Consulta

```text
destroy target creature
```

#### Qué decir

> Este es el camino más directo. Estamos pidiendo búsqueda literal sobre el texto Oracle. No hay interpretación semántica. Si esas palabras aparecen en la carta, la carta puede aparecer como resultado.

#### Qué remarcar

- sirve para búsqueda exacta
- es útil cuando el usuario conoce el wording
- no es búsqueda conceptual

### Parte B — búsqueda semántica

#### Consulta

```text
blink creatures
```

O:

```text
good mana dorks
```

O:

```text
loot cards
```

La opción **Interpret MTG slang** ya viene activada por defecto en la web semántica.

#### Qué decir

> Acá ya no buscamos coincidencia exacta. Buscamos por concepto. El sistema compara la consulta contra representaciones vectoriales del texto de las cartas.

> Además, agregamos una capa inicial de normalización de jerga de Magic. Eso permite que términos como “blink” o “mana dork” se traduzcan a una consulta semántica más útil, sin perder la consulta original.

#### Qué remarcar

- diferencia entre búsqueda exacta y búsqueda conceptual
- la normalización de jerga mejora la consulta, no reemplaza todo el sistema
- la calidad sigue siendo aproximada
- para el demo conviene usar ejemplos de jerga de alta señal, como `blink creatures`, `good mana dorks` o `loot cards`, antes que consultas más abiertas como `board wipe`

### Limitación actual / mejora futura

- **Limitación actual:** la búsqueda semántica todavía depende mucho de prompts estables y de un conjunto chico de términos de jerga bien cubiertos.
- **Mejora futura:** sumar evaluación offline, mejor reranking y una estrategia híbrida que combine semántica con señales léxicas.

### Frase de transición

> Hasta acá todo fue texto. La siguiente parte cambia la base de recuperación y pasa a imágenes.

---

## 4. Demo web: búsqueda por arte — 2 minutos

Ir a `/art-search`.

### Consultas recomendadas

Usar una de estas:

```text
cat in the art
```

```text
angel with wings
```

```text
lightning in the sky
```

Si quieren algo más expresivo:

```text
the world is ending
```

### Qué decir

> Esta página está separada a propósito de la búsqueda textual. La razón es que la base de recuperación es distinta. Acá no estamos embebiendo texto de cartas. Estamos consultando un índice de imágenes construido a partir de los art crops cacheados localmente.

> Otra decisión importante es que esta búsqueda es local y acotada. No baja imágenes en vivo ni indexa sobre la marcha. Solo trabaja sobre el universo de sets que fueron cacheados e indexados antes.

> Por eso el estado del corpus y del índice aparece de manera explícita. Preferimos bloquear y explicar el problema antes que fingir que la búsqueda cubre todo Magic.

### Qué remarcar

- página separada
- resultados centrados en la imagen
- alcance explícito
- comportamiento offline-first

### Si los resultados son buenos

> Acá se ve bien el valor del sistema: una búsqueda visual local y reproducible sobre un corpus definido.

### Si los resultados no son tan buenos

> Como esto es recuperación visual y además sobre un corpus acotado, algunos resultados son aproximados. Igual, el sistema deja claro sobre qué corpus está buscando y cómo está rankeando.

### Limitación actual / mejora futura

- **Limitación actual:** la calidad visual está acotada por los sets cacheados antes del demo.
- **Mejora futura:** ampliar cobertura, reportar mejor qué sets están representados y combinar la similitud visual con filtros simples de Magic cuando haga falta.

### Frase de transición

> La última parte del demo muestra el mismo backend, pero consumido desde Codex mediante MCP.

---

## 5. Demo MCP con Codex — 3 a 4 minutos

Esta es la parte más fuerte si quieren destacar arquitectura y extensibilidad.

### Objetivo de esta parte

Mostrar que:

- Codex no está adivinando a partir del repo
- Codex está usando herramientas estructuradas
- las respuestas pueden incluir imágenes locales y procedencia exacta

### Paso 1 — estado del sistema

#### Prompt

```text
Use ScrAIFall to show the current local demo readiness status.
```

#### Qué decir

> Antes de correr consultas en vivo, le puedo pedir al servidor MCP que me diga el estado local del sistema. Eso incluye base de datos, índice textual, universo de imágenes e índice visual.

> Esto es útil porque el proyecto separa claramente la disponibilidad de la búsqueda semántica textual y la disponibilidad de la búsqueda por arte.

### Paso 2 — búsqueda semántica con filtros

#### Prompt

```text
Use ScrAIFall to find good mana dorks with mana value 3 or less.
```

#### Qué decir

> Acá Codex no está interactuando con una caja de texto genérica. Está usando una herramienta MCP con un contrato explícito. Hay un modo principal de consulta y además filtros estructurados de Magic, como mana value.

> Eso vuelve la integración mucho más clara desde el punto de vista de ingeniería. El modelo no solo redacta; también invoca herramientas tipadas sobre el backend.

> Para el demo, esta consulta es más estable que algo como “board wipe”, porque combina un término de jerga muy conocido con un filtro simple y fácil de explicar.

#### Qué remarcar

- aparece el tool call exacto
- aparece también la llamada Python del backend
- si hubo normalización semántica, también se ve
- la respuesta es reproducible

### Paso 3 — búsqueda por arte con imágenes renderizadas

#### Prompt recomendado

```text
Use ScrAIFall to find 6 cards with cats in the art and render the cached images.
```

Alternativas:

```text
Use ScrAIFall to find 6 cards where the art feels like the world is ending, and render the cached images.
```

```text
Use ScrAIFall to find people eating food in the art, but only red cards. Render the cached images.
```

#### Qué decir

> Esta es la misma capacidad de recuperación visual que vimos en la web, pero ahora expuesta como herramienta MCP. Como el servidor devuelve rutas locales de imágenes cacheadas, Codex puede renderizarlas directamente en el chat.

> Para el curso, además nos interesaba mostrar procedencia completa. Entonces la respuesta incluye el tool call, la llamada al backend, la base de recuperación y el alcance efectivo del corpus.

#### Qué remarcar

- salida centrada en imágenes
- imágenes locales, no remotas
- procedencia explícita
- alcance del universo visible

### Paso 4 opcional — búsqueda imagen a imagen

Solo si ya tienen un JPG o PNG preparado.

#### Prompt

```text
Use ScrAIFall to find similar art from /absolute/path/to/reference.jpg and render the best cached matches.
```

#### Qué decir

> Acá cambiamos de entrada. En vez de texto, usamos una imagen de referencia local. Pero seguimos reutilizando el mismo corpus visual y el mismo índice local.

#### Cuándo omitirlo

Si el tiempo está justo o la imagen no está bien preparada, mejor saltearlo.

### Cierre corto de esta sección

> Lo importante de MCP acá es que convierte a ScrAIFall en un sistema reutilizable por otras interfaces. Ya no es solo una app web. Es también un conjunto de herramientas locales para un cliente como Codex.

### Limitación actual / mejora futura

- **Limitación actual:** una buena demo con MCP todavía depende en parte de cómo el cliente presenta las respuestas.
- **Mejora futura:** empujar más reglas de presentación al propio contrato MCP y sumar plantillas de demo más guiadas.

---

## 6. Cierre — 1 minuto

### Qué decir

> Para cerrar, lo principal del proyecto no es solo la lista de features. Lo principal es la arquitectura. Separamos metadata, imágenes y embeddings, centralizamos la recuperación en una sola capa y después la reutilizamos desde varias interfaces: CLI, notebooks, web y MCP.

> El sistema también deja claros sus límites. La búsqueda visual depende del corpus local cacheado. La calidad semántica todavía puede mejorar. Y el servidor MCP es deliberadamente read-only. Pero justamente esos límites están explicitados en el diseño.

> Entonces, más que una demo de búsqueda, esto es una demo de una arquitectura local de recuperación que ya tiene una base sólida para crecer.

### Limitación actual / mejora futura

- **Limitación actual:** hoy el valor principal está en la arquitectura y en la transparencia del sistema, más que en una cobertura perfecta de búsqueda.
- **Mejora futura:** mejorar cada modo por separado sin romper la idea central de un backend único reutilizado por varias interfaces.

---

## 7. Prompts exactos recomendados

## 7.1 Web

### Búsqueda literal

```text
destroy target creature
```

### Búsqueda semántica

```text
good mana dorks
```

### Búsqueda semántica con slang

```text
blink creatures
```

### Búsqueda semántica alternativa

```text
loot cards
```

### Búsqueda por arte

```text
cat in the art
```

### Búsqueda por arte, alternativa segura

```text
angel with wings
```

### Búsqueda por arte, prompt más expresivo

```text
the world is ending
```

## 7.2 MCP / Codex

### Estado

```text
Use ScrAIFall to show the current local demo readiness status.
```

### Semántica con filtros

```text
Use ScrAIFall to find good mana dorks with mana value 3 or less.
```

### Arte con imágenes

```text
Use ScrAIFall to find 6 cards with cats in the art and render the cached images.
```

### Arte con filtro de color

```text
Use ScrAIFall to find people eating food in the art, but only red cards. Render the cached images.
```

### Imagen a imagen

```text
Use ScrAIFall to find similar art from /absolute/path/to/reference.jpg and render the best cached matches.
```

---

## 8. Prompts de respaldo

### Respaldo para texto semántico

- `mana dorks`
- `graveyard reanimation`
- `discard then draw`
- `single target removal`

### Respaldo para arte

- `lotus flower`
- `angel with wings`
- `lightning in the sky`
- `forest landscape`
- `island surrounded by water`

---

## 9. Cosas que conviene repetir durante el demo

- un backend, varias interfaces
- el alcance local es una decisión de diseño
- la procedencia visible es parte del producto
- MCP no reemplaza el backend; lo expone de otra forma

---

## 10. Plan de contingencia

### Si la web falla o está lenta

Pasar rápido a:

- `docs/architecture.md`
- demo de MCP con Codex

### Si una consulta semántica sale floja

Decir:

> La recuperación semántica es aproximada, así que cambio a un ejemplo más estable para que se vea mejor la idea.

Y usar un prompt de respaldo.

### Si una consulta de arte sale floja

Cambiar a:

- `angel with wings`
- `lotus flower`
- `lightning in the sky`

### Si MCP reporta un problema de readiness

Usarlo a favor:

> Esto también muestra una decisión del sistema: en vez de fallar en silencio, reporta exactamente qué parte del estado local falta.

---

## 11. Checklist final del presentador

- `uv run scraifall status` está sano
- la app local está corriendo
- `/search` está abierto
- `/art-search` está abierto
- Codex puede usar ScrAIFall
- un prompt semántico ya fue probado
- un prompt de arte ya fue probado
- un prompt de respaldo está listo
- si habrá imagen a imagen, el JPG o PNG está preparado
- `docs/architecture.md` está abierto

---

## 12. Documentos complementarios

- `/Users/daniels/git/scraifall/docs/demo_runbook.md`
- `/Users/daniels/git/scraifall/docs/architecture.md`
- `/Users/daniels/git/scraifall/docs/design_document_es.md`
- `/Users/daniels/git/scraifall/docs/mcp_server.md`
- `/Users/daniels/git/scraifall/docs/mcp_demo_prompts.md`

Este guion sirve para presentar. Los otros documentos sirven para profundizar en arquitectura y diseño.
