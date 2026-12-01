# Documento de Diseño — ScrAIFall

## 1. Resumen

ScrAIFall es un sistema local para explorar cartas de [*Magic: The Gathering*](https://magic.wizards.com/en)
con datos públicos de [Scryfall](https://scryfall.com).

El sistema reúne tres capacidades:

- búsqueda textual exacta sobre una base local de cartas
- búsqueda semántica por concepto sobre índices vectoriales persistidos
- búsqueda visual sobre un corpus local de imágenes cacheadas

El proyecto es una demostración académica, no un reemplazo de Scryfall ni un sistema listo para
producción. Su valor está en cómo combina una base estructurada, búsqueda vectorial, un corpus de
imágenes acotado y varias interfaces locales sobre una misma capa de recuperación.

## 2. Problema

Buscar cartas de *Magic: The Gathering* no es solo filtrar texto. El problema cambia cuando el
sistema debe trabajar localmente, sin depender de una API remota durante la consulta, y además debe
cubrir más de un tipo de búsqueda.

Aquí aparecen cuatro necesidades:

1. **Las cartas combinan texto, estructura y contenido visual.**
   No basta con guardar nombre y *texto Oracle* (el texto de reglas canónico que mantiene Scryfall,
   no el impreso en la carta física). También importan sets, tipos, variantes de imagen y metadatos
   del arte.

2. **Las consultas no siempre son literales.**
   Un usuario puede buscar por nombre exacto, por una frase del *texto Oracle*, por un concepto como
   “board wipe” o “mana dork”, o por una idea visual como “cards with cats in the art”.

3. **La búsqueda visual requiere otra infraestructura.**
   Una base relacional sirve para la parte estructurada. No resuelve por sí sola la similitud entre
   imágenes ni las consultas de texto a imagen.

4. **La demostración debe ser explicable.**
   No alcanza con devolver resultados: el sistema debe mostrar qué consulta ejecutó, qué índice usó
   y cuál fue el alcance real del corpus.

El problema, entonces, no es solo indexar cartas. Es diseñar un sistema local que soporte
recuperación léxica, semántica y visual sin perder trazabilidad ni control sobre el estado local.

## 3. Objetivos

### 3.1 Objetivo general

Diseñar e implementar un sistema local para explorar cartas de *Magic: The Gathering* mediante
consultas textuales y visuales. La arquitectura debe combinar almacenamiento estructurado, índices
vectoriales y un corpus de imágenes en disco.

### 3.2 Objetivos específicos

- Sincronizar datos canónicos de cartas desde los *bulk exports* de Scryfall hacia una base local.
- Soportar búsqueda por nombre y búsqueda léxica sobre *texto Oracle*.
- Soportar búsqueda semántica textual mediante vectores persistidos.
- Construir un corpus local de imágenes útil para visualización y recuperación visual.
- Soportar búsqueda de arte por texto y búsqueda imagen a imagen sobre ese corpus.
- Exponer el sistema a través de varias interfaces: Python/notebooks, web local y MCP para Codex.
- Mantener las superficies de consulta en modo de solo lectura.
- Hacer visible la procedencia de los resultados y el estado local necesario para obtenerlos.

## 4. Alcance

### 4.1 Incluido en la versión actual

- Ingesta local de datos masivos de Scryfall.
- Persistencia estructurada en SQLite.
- Índice FTS para recuperación léxica.
- Índice vectorial de texto en [ChromaDB](https://www.trychroma.com/).
- Corpus local de imágenes en disco con alcance configurable por sets.
- Índice vectorial de imágenes para recuperación de arte.
- Interfaz web local para búsqueda textual y visual.
- Servidor [MCP](https://modelcontextprotocol.io/introduction) local y de solo lectura para
  integrarse con [Codex](https://developers.openai.com/codex/).

### 4.2 Fuera de alcance en esta etapa

- Servicio remoto multiusuario.
- Descargas automáticas bajo demanda desde la web.
- Almacenamiento de binarios de imagen dentro de SQLite.
- Soporte amplio de formatos subidos por el usuario más allá de los necesarios para la demostración.
- Ajuste fino de modelos o evaluación a escala de producción.

Estas exclusiones reflejan el mismo límite señalado en la introducción: ScrAIFall es una
demostración académica funcional, no un producto final desplegado a gran escala.

## 5. Criterios de diseño

Las decisiones del proyecto siguen algunos criterios simples.

### 5.1 Operación local

Una vez preparados los datos y los índices, las consultas se ejecutan localmente, lo que reduce la
dependencia de red durante la demostración y hace el comportamiento más reproducible.

### 5.2 Separación de responsabilidades

Cada capa resuelve un problema distinto:

- SQLite guarda el estado estructurado y actúa como fuente de verdad.
- ChromaDB guarda vectores para recuperación semántica.
- El sistema de archivos guarda las imágenes cacheadas.
- La capa de recuperación coordina las consultas sobre esas fuentes.

### 5.3 Estado explícito

Las interfaces de consulta no reconstruyen índices ni descargan imágenes en segundo plano. Si falta
alguna pieza del estado local, el sistema debe decirlo de forma explícita.

### 5.4 Universo visual acotado

El corpus textual cubre todas las cartas sincronizadas. El corpus de imágenes, en cambio, se
restringe a un subconjunto definido por sets, lo que mantiene bajo control el tamaño del sistema y
deja claro el alcance real de la búsqueda visual.

Para mantener la demostración coherente, la búsqueda de cartas expuesta por MCP también usa por
defecto ese mismo universo guardado cuando no se especifica un alcance explícito. El corpus completo
sigue disponible, pero como pedido explícito del usuario, no como comportamiento por defecto.

### 5.5 Salidas explicables

La demostración requiere más que una lista de resultados. También necesita mostrar qué herramienta
se usó, qué consulta efectiva se ejecutó y qué corpus o índice intervino en la respuesta.

## 6. Arquitectura general

La arquitectura se puede leer como cinco capas: fuente de datos, ingesta, almacenamiento,
recuperación e interfaces.

```mermaid
flowchart LR
    S[Scryfall\nbulk data e image URLs] --> I[Ingesta y normalización]
    I --> Q[(SQLite)]
    I --> F[data/images/]
    Q --> R[Capa de recuperación]
    Q --> V[(ChromaDB)]
    F --> V
    V --> R
    R --> N[Notebooks / Python API]
    R --> W[Web local]
    R --> M[MCP / Codex]
```

SQLite concentra el estado estructurado. ChromaDB se usa para búsqueda por similitud. El sistema de
archivos guarda las imágenes cacheadas. La capa de recuperación se apoya en esas tres piezas y
expone una interfaz común al resto del sistema.

### 6.1 Lectura por capas

- **Fuente de datos:** Scryfall provee el dataset canónico y las URLs de imágenes.
- **Ingesta:** transforma ese material a un formato interno estable para consulta local.
- **Almacenamiento:** divide estructura, vectores e imágenes en soportes distintos.
- **Recuperación:** decide qué camino usar según el tipo de consulta.
- **Interfaces:** exponen la misma capa base a usuarios humanos o a asistentes como Codex.

### 6.2 Idea arquitectónica principal

La arquitectura no intenta resolver todo en una sola base o una sola interfaz. Usa el componente más
conveniente para cada parte y centraliza la lógica de consulta en una capa de recuperación común, lo
que evita duplicar reglas entre notebooks, web y MCP. Ese diseño tiene un costo: mantener tres
interfaces sobre la misma capa de recuperación obliga a cuidar la coherencia entre ellas cada vez
que la capa cambia.

## 7. Ingesta y preparación de datos

La primera etapa del sistema transforma el material de Scryfall en un estado local utilizable.

```mermaid
flowchart TD
    A[Bulk export de Scryfall] --> B[Descarga o reutilización local]
    B --> C[Lectura por streaming]
    C --> D[Normalización de cartas, caras e imágenes]
    D --> E[Reemplazo de tablas en SQLite]
    E --> F[Reconstrucción de FTS]
    F --> G[Marcado de índice semántico como desactualizado]
```

### 7.1 Por qué hay una etapa de normalización

El formato original de Scryfall es rico, pero no está optimizado para las consultas locales del
proyecto. La normalización extrae y organiza:

- datos de la carta principal
- datos de caras cuando aplica
- metadatos de imágenes
- campos auxiliares para búsqueda y visualización

### 7.2 Por qué se reemplaza el estado estructurado

La sincronización trabaja como una reconstrucción controlada del estado estructurado. Ese enfoque es
fácil de razonar, evita desalineaciones entre ejecuciones y funciona bien para una arquitectura
basada en snapshots bulk y no en escritura transaccional incremental.

## 8. Diseño de datos y almacenamiento

### 8.1 SQLite como fuente de verdad

SQLite concentra la representación estructurada del sistema:

- cartas
- caras de cartas
- metadatos de imágenes
- tablas de ejecución (*runs*)
- índice FTS para búsqueda textual

Se eligió SQLite por tres razones prácticas: es simple de operar, funciona bien en entorno local y
alcanza para el tamaño actual del proyecto. A cambio, se renuncia a las capacidades de un motor
orientado a despliegue distribuido, algo que esta demostración de curso no necesita.

### 8.2 ChromaDB para búsqueda semántica

Las búsquedas por similitud, tanto de texto como de imágenes, se resuelven en ChromaDB. SQLite se
usa para estructura y filtrado. ChromaDB se usa para vectores y recuperación vectorial. Esa
separación evita forzar a una sola herramienta a resolver dos problemas distintos.

### 8.3 Imágenes en disco, no en la base de datos

Las imágenes se guardan en `data/images/`. SQLite conserva solo los metadatos necesarios:

- qué carta tiene imagen
- qué variantes están disponibles
- dónde está el archivo local
- cuál fue el estado de descarga

Guardar binarios en SQLite habría aumentado el tamaño de la base y mezclado responsabilidades.
Mantener archivos en disco y metadatos en la base deja el diseño más simple y facilita su uso desde
la web y desde Codex.

### 8.4 Modelo de datos resumido

En términos conceptuales, el sistema mantiene cuatro grupos de datos:

- **datos canónicos de cartas**
- **metadatos de imágenes**
- **estado de ejecuciones** de sincronización, caché e indexado
- **vectores persistidos** para texto e imagen

Esta división permite responder preguntas distintas sin mezclar responsabilidades. SQLite responde
qué cartas existen y qué metadatos tienen. ChromaDB responde qué elementos son similares. El sistema
de archivos aporta los artefactos visuales concretos.

```mermaid
erDiagram
    cards ||--o{ card_faces : has
    cards ||--o{ images : has
    bulk_sync_runs {
        int id
        string bulk_type
        string updated_at
        string local_path
        string status
    }
    image_cache_runs {
        int id
        string image_versions
        string set_scope
        string status
    }
    image_index_runs {
        int id
        string model_name
        string image_version
        string set_scope
        string status
    }
    cards {
        string scryfall_id
        string oracle_id
        string name
        string type_line
        string oracle_text
        string search_text
        string set_code
        string rarity
        int has_image
    }
    card_faces {
        string card_id
        int face_index
        string name
        string oracle_text
    }
    images {
        string image_id
        string card_id
        string image_version
        string local_path
        string status
    }
```

## 9. Diseño del corpus de imágenes

El corpus textual cubre todas las cartas sincronizadas. El corpus de imágenes es más pequeño y se
maneja de forma explícita.

```mermaid
flowchart TD
    A[Corpus total de cartas sincronizadas] --> B{¿La carta pertenece\nal universo de imágenes?}
    B -- Sí --> C[Descargar variantes\nnormal y art_crop]
    B -- No --> D[Guardar solo metadatos\nde imagen en SQLite]
    C --> E[data/images/]
    C --> F[images en SQLite]
    D --> F
    E --> G[Índice visual en ChromaDB]
```

### 9.1 Universo de imágenes

El sistema no descarga todas las imágenes posibles: define un **universo de imágenes** a partir de
sets seleccionados. Solo ese subconjunto controla qué archivos se cachean y qué imágenes entran en
la búsqueda visual.

Esta restricción es intencional: reduce almacenamiento, acorta tiempos de indexado y evita dar a
entender que la búsqueda visual cubre más de lo que realmente cubre.

### 9.2 Variantes elegidas

El proyecto conserva dos variantes por carta:

- `normal`, útil para mostrar la carta completa
- `art_crop`, útil para indexado y recuperación visual centrada en el arte

La combinación cubre lo necesario para la interfaz y para la parte multimodal sin inflar el corpus
con variantes poco usadas en la demostración.

### 9.3 Consecuencia práctica de este diseño

El corpus textual en SQLite sigue cubriendo todas las cartas sincronizadas. Sin embargo, el alcance
*por defecto* de una consulta textual vía MCP (`search_cards`) ya no es automáticamente ese corpus
completo: cuando no se especifica `set_codes`, la consulta usa el universo de imágenes guardado por
defecto, igual que la búsqueda visual. El usuario puede pedir explícitamente el corpus completo con
`all_sets=True` como escape hatch.

La búsqueda visual no tiene un escape equivalente: solo puede trabajar sobre el subconjunto de
imágenes efectivamente cacheadas e indexadas, sin importar qué parámetros se pasen. Esta diferencia
—alcance por defecto configurable en texto, alcance fijo por cobertura real en imágenes— es una
decisión de arquitectura, no un error del sistema.

## 10. Diseño de recuperación

La capa de recuperación decide qué ruta seguir según el tipo de consulta y luego devuelve resultados
en un formato común.

```mermaid
flowchart TD
    Q[Consulta del usuario] --> T{Tipo de consulta}
    T -- Nombre --> N[Búsqueda nominal / FTS en SQLite]
    T -- Oracle literal --> O[FTS en SQLite]
    T -- Semántica textual --> S[Vectores de texto en ChromaDB]
    T -- Texto a arte --> A[Vectores de imagen en ChromaDB]
    T -- Imagen a imagen --> I[Similitud visual en ChromaDB]
    N --> D[Normalización y deduplicación]
    O --> D
    S --> D
    A --> D
    I --> D
    D --> R[Resultados con metadatos\ne imágenes disponibles]
```

El alcance por set (universo guardado o corpus completo) ya no es exclusivo de la ruta visual.
Desde que `search_cards` adopta por defecto el universo de imágenes guardado, ese mismo parámetro de
alcance atraviesa casi todas las rutas de recuperación expuestas por MCP, no solo la visual.

### 10.1 Recuperación textual exacta

Se usa para búsquedas por nombre y para coincidencias literales sobre *texto Oracle*. Es la línea base
del sistema y también la forma más precisa de consultar textos bien definidos.

### 10.2 Recuperación semántica textual

Se usa cuando la consulta apunta a significado y no a coincidencia exacta. En este modo interviene
el índice vectorial textual, y de forma opcional una capa de normalización de jerga de MTG.

### 10.3 Recuperación semántica visual

Se usa cuando el usuario describe una idea visual con texto, por ejemplo “cats in the art”. La
consulta se transforma en un vector y se compara contra vectores calculados sobre imágenes
`art_crop` del corpus local.

### 10.4 Recuperación imagen a imagen

Se usa cuando el usuario ya tiene una imagen de referencia y quiere encontrar cartas visualmente
similares dentro del universo local activo.

### 10.5 Normalización y deduplicación

Después de recuperar candidatos, el sistema normaliza la salida a un formato común. Entre otras
cosas:

- deduplica por identidad de carta cuando hay múltiples impresiones
- elige una impresión representativa dentro del alcance activo
- adjunta metadatos e imágenes locales cuando existen

Esta etapa es importante porque permite que varias estrategias de recuperación compartan la misma
salida hacia notebooks, web y MCP.

## 11. Normalización semántica y jerga de MTG

El dominio tiene vocabulario propio. Términos como “board wipe”, “mana dork” o “blink” no siempre
aparecen literalmente en el *texto Oracle*, pero sí expresan conceptos relevantes para la búsqueda.

Para mejorar la recuperación semántica textual, el sistema incorpora una capa de normalización
curada para términos de alta confianza: la consulta original no se reemplaza, se enriquece, lo que
permite adaptar la búsqueda al lenguaje real del dominio sin cambiar el modelo base.

El papel de esta capa no es “entender mejor Magic” en abstracto. Su función es reducir la distancia
entre la forma en que habla la comunidad y la representación que entra al índice semántico.

En la versión actual, esta capa ya no se limita a reescribir la consulta antes del embedding.
También ejecuta un pase léxico pequeño sobre *texto Oracle* usando expansiones curadas del concepto
detectado. Por ejemplo, una consulta como “board wipe” puede activar expresiones como “destroy all
creatures”, “all creatures” o “each creature”. Luego, el sistema mezcla la señal semántica con ese
apoyo léxico y reordena los candidatos.

Esta decisión es deliberadamente heurística. No busca reemplazar la recuperación semántica por reglas.
Busca corregir un problema concreto del dominio: hay términos de comunidad que el modelo base no siempre
mapea bien, aunque sí existan frases Oracle muy cercanas que conviene aprovechar.

En algunos conceptos de alta confianza, como la eliminación masiva, el reordenamiento también puede
aplicar un piso más fuerte. La idea es simple: si una carta tiene texto Oracle claramente alineado con
un “board wipe”, no debería quedar detrás de vecinos semánticos débiles solo por ruido del embedding.

### 11.1 Qué pasa con una consulta semántica cuando hay jerga

Cuando esta opción está activa, la consulta pasa por una etapa adicional antes de entrar al índice
vectorial. Esa etapa detecta jerga conocida, construye una formulación semántica más explícita y,
si corresponde, agrega un apoyo léxico pequeño sobre *texto Oracle*.

```mermaid
flowchart TD
    A[Consulta semántica del usuario\n"board wipe"] --> B[normalize_mtg_query]
    B --> C{¿Hay jerga\nMTG habilitada?}
    C -- no --> D[Usar la consulta original\ncomo consulta semántica]
    C -- sí --> E[Detectar concepto\nmass_removal]
    E --> F[Construir consulta semántica normalizada\n"board wipe; concepts: remove many permanents or clear the battlefield, especially creatures"]
    E --> G[Generar expansiones léxicas\n"destroy all creatures"\n"all creatures"\n"each creature"]
    D --> H[Embeddings de la consulta]
    F --> H
    H --> I[Búsqueda vectorial en el índice textual]
    G --> J[Búsquedas FTS sobre texto Oracle]
    I --> K[Mezcla de candidatos por oracle_id]
    J --> K
    K --> L[Reordenamiento heurístico\nscore semántico + bonus léxico + fuerza del concepto]
    L --> M[Top-k final con explicación]
```

En pseudocódigo, el recorrido es este:

```text
si el modo de consulta no es semantic:
    usar el camino normal de name, oracle o filtros

normalizada = normalize_mtg_query(query) si normalize_mtg_lingo else passthrough
consulta_semantica = normalizada.semantic_query

candidatos_semanticos = vector_search(consulta_semantica)

si hay conceptos detectados con expansiones léxicas:
    candidatos_lexicos = oracle_text_search(cada expansion)
    mezclados = merge_by_oracle_id(candidatos_semanticos, candidatos_lexicos)
    reordenados = boost_cards_with_lexical_hits(mezclados, fuerza_del_concepto)
si no:
    reordenados = candidatos_semanticos

devolver top_k(reordenados)
```

La consecuencia práctica es simple: la recuperación sigue siendo semántica, pero deja de depender
solo del embedding cuando la consulta usa jerga muy típica del juego. En consultas como “board
wipe”, “mana dork” o “blink creatures”, esa ayuda extra acerca la búsqueda al lenguaje real de
Magic sin tocar el índice base ni alterar las búsquedas exactas por nombre o por texto Oracle.

## 12. Interfaces del sistema

ScrAIFall expone tres superficies principales.

### 12.1 API de Python y notebooks

Es la interfaz más flexible para exploración, evaluación y comparación de resultados. Fue la
primera superficie del proyecto y sigue siendo la más útil para experimentar con consultas,
umbrales y corpus.

### 12.2 Web local

La web está pensada para exploración interactiva y demostración. Sigue el mismo principio del resto
del sistema. Si falta un índice o un corpus, informa el problema y sugiere el comando a ejecutar,
pero no modifica el estado local por su cuenta.

```mermaid
flowchart TD
    A[Request del navegador] --> B[FastAPI route]
    B --> C[Parseo de controles]
    C --> D{Modo de consulta}
    D -- nombre --> E[find_cards name=...]
    D -- Oracle --> F[find_cards oracle=...]
    D -- semántica --> G[Verificar índice textual]
    G -- listo --> H[find_cards semantic=...]
    G -- no listo --> I[Renderizar mensaje de ayuda]
    E --> J[Construir contexto]
    F --> J
    H --> J
    I --> J
    J --> K[Jinja renderiza HTML]
```

En la búsqueda visual, el flujo cambia un poco. Primero se valida el universo de imágenes y el
estado del índice visual. Recién después se elige entre búsqueda texto a arte, referencia por carta
o referencia por imagen subida.

### 12.3 MCP local para Codex

La interfaz [MCP](https://modelcontextprotocol.io/introduction) convierte ScrAIFall en una
superficie de herramientas para [Codex](https://developers.openai.com/codex/). Sin MCP, un asistente
como Codex tendría dos alternativas pobres: inspeccionar archivos del repositorio e inferir cómo
consultar los datos, o responder de forma ad hoc sin acceso directo a la capa de recuperación. Con
MCP, el asistente ya no necesita deducir cómo buscar: llama directamente a herramientas de búsqueda
de cartas, búsqueda semántica y recuperación visual.

Desde el punto de vista arquitectónico, MCP cumple dos funciones: hace la demostración más trazable
y separa la interfaz conversacional de los detalles internos de almacenamiento e indexado.

En la versión actual, ese rol creció un poco más. MCP no solo expone herramientas: también lleva
parte de la intención de presentación del sistema. Esto importa porque un chat externo a este
repositorio no conoce las instrucciones locales del proyecto. Por eso, ciertas señales que antes
podían vivir solo en documentación o en `AGENTS.md` ahora viajan dentro de la propia respuesta MCP.

#### Modelo de transporte

La implementación actual usa un servidor MCP local por `stdio`.

```mermaid
flowchart LR
    C[Codex / cliente MCP] <--> S[Servidor MCP local\nscraifall-mcp]
    S --> H[Handlers Python]
    H --> R[Capa de recuperación]
    R --> Q[(SQLite)]
    R --> V[(ChromaDB)]
    R --> F[data/images/]
```

Usar `stdio` como transporte implica que:

- Codex lanza el servidor localmente
- las llamadas viajan por entrada y salida estándar
- el servidor corre en la misma máquina que el repositorio y los datos
- no hay despliegue HTTP remoto en esta etapa

#### Flujo lógico de una consulta MCP

```mermaid
flowchart TD
    A[Prompt en Codex] --> B[Llamada MCP]
    B --> C[Servidor scraifall-mcp]
    C --> D[Validación y normalización de inputs]
    D --> E[Chequeo de estado listo]
    E -- listo --> F[Llamada a la capa de recuperación]
    E -- no listo --> G[Respuesta bloqueada con explicación]
    F --> H[Serialización de resultados]
    H --> I[Respuesta estructurada a Codex]
    G --> I
```

Ese flujo general describe la forma de una llamada MCP. Para la presentación también conviene tener
un ejemplo concreto de extremo a extremo. El siguiente diagrama muestra qué pasa cuando Codex usa
ScrAIFall para una búsqueda visual y luego renderiza imágenes locales en la respuesta.

```mermaid
sequenceDiagram
    participant U as Usuario
    participant C as Codex
    participant M as ScrAIFall MCP
    participant R as Capa de recuperación
    participant V as Índice visual
    participant F as Caché de imágenes

    U->>C: Prompt en lenguaje natural
    C->>M: search_art(query="cats in the art", ...)
    M->>M: validar inputs y chequear readiness
    M->>R: find_cards_by_image_query(...)
    R->>V: consultar embeddings visuales
    R->>F: resolver imágenes locales cacheadas
    R-->>M: resultados normalizados
    M-->>C: results + query_info + universe_info + presentation_guidance
    C-->>U: imágenes renderizadas + procedencia
```

Este ejemplo es útil porque concentra casi todas las decisiones de diseño de la capa MCP: uso de
herramientas explícitas, chequeo de estado antes de consultar, reutilización del backend compartido,
entrega de rutas locales y presentación trazable de la respuesta.

#### Superficie de herramientas

La interfaz MCP actual expone herramientas de solo lectura. Las más importantes son:

- `search_cards`: búsqueda de cartas por nombre, Oracle o semántica
- `search_art`: búsqueda de arte por texto sobre el corpus visual local
- `find_similar_art_from_card`: búsqueda visual a partir de una carta ya conocida
- `find_similar_art_from_path`: búsqueda visual a partir de una imagen local del usuario
- `get_card_image`: obtención de imágenes cacheadas de una carta
- `get_system_status`: consulta compacta del estado local para demostraciones y chequeos previos

Además, la superficie MCP actual acepta un conjunto pequeño de filtros estructurados:

- `colors`: colores impresos de la carta
- `color_identity`: identidad de color estilo Commander
- `mana_value`, `mana_value_min`, `mana_value_max`: filtros de valor de maná

Estos filtros se aplican no solo a `search_cards`, sino también a las rutas visuales principales.
Eso permite hacer consultas más controladas sin convertir MCP en una API general demasiado amplia.

La decisión de mantener esta superficie pequeña es importante. Ayuda a que la demostración sea
predecible y reduce la posibilidad de que la interfaz conversacional haga cosas fuera del alcance
del proyecto.

#### Contrato de respuesta y procedencia

Las respuestas MCP ya no devuelven solo una lista de resultados. En la versión actual, las rutas de
búsqueda comparten una estructura estable con cuatro piezas principales:

- `results`: resultados normalizados de cartas o imágenes
- `query_info`: consulta efectiva que realmente se ejecutó
- `universe_info`: alcance efectivo del corpus o universo visual usado
- `status` y `message`: estado listo, bloqueado o vacío, con explicación breve

Esta decisión cumple dos objetivos. Primero, evita que el cliente tenga que reconstruir por su
cuenta qué pasó. Segundo, vuelve más fácil mostrar procedencia completa en una demostración:

- herramienta MCP invocada
- llamada Python del backend
- base de recuperación usada
- consulta original y consulta normalizada, cuando hubo normalización semántica
- alcance efectivo y filtros efectivos

En otras palabras, la trazabilidad ya no depende solo del texto que redacta el asistente. Pasa a
ser parte del contrato de la interfaz.

#### Guía de presentación embebida

Las respuestas de búsqueda incluyen también un bloque `presentation_guidance`. Ese bloque resume cómo
conviene presentar los resultados fuera del repositorio: lista textual, salida centrada en imágenes,
resumen de estado o refinamientos de presentación útiles para el demo.

Esto resuelve un problema práctico de arquitectura. Un cliente como Codex puede usar ScrAIFall en un
chat que no conoce los documentos internos del proyecto. Si la guía de presentación viaja en la
respuesta, la forma recomendada de mostrar resultados no depende de contexto oculto.

#### Por qué MCP es de solo lectura

La capa MCP no sincroniza datos, no descarga imágenes y no reconstruye índices. Solo consulta el
estado actual del sistema.

Esta restricción de solo lectura tiene tres ventajas:

- evita efectos secundarios durante una conversación
- mantiene trazabilidad entre consulta y estado local
- separa con claridad la preparación del sistema y el uso del sistema

#### Entrega de imágenes en MCP

MCP no devuelve binarios de imagen. Devuelve rutas locales absolutas a imágenes ya cacheadas.

Devolver rutas en vez de binarios encaja bien con el objetivo del proyecto:

- mantiene la interfaz liviana
- reutiliza el caché visual ya existente
- permite que Codex renderice imágenes locales en la misma máquina

Por defecto, las herramientas visuales prefieren trabajar sobre el universo de imágenes guardado en
la configuración local. Esa misma decisión también afecta `search_cards` cuando no se explicita
`set_codes`: en MCP, el comportamiento por defecto prioriza el universo visual preparado para la
demostración y no todo el corpus sincronizado. El corpus textual completo sigue disponible, pero como
pedido explícito.

Ese detalle puede parecer menor, pero cambia el comportamiento del sistema: el alcance por defecto
deja de ser “todo lo que existe en SQLite” y pasa a ser “lo que esta máquina tiene preparado para el
demo”.

#### Valor para la presentación

MCP vuelve la demostración más sólida por dos motivos. Primero, muestra el sistema como una
arquitectura con interfaces bien definidas y no solo como una web local. Segundo, hace más visible
la procedencia de las respuestas: qué herramienta se llamó, qué consulta efectiva se ejecutó y qué
corpus intervino.

En la práctica, el flujo recomendado para una demostración con Codex hoy es:

1. llamar primero a `get_system_status`
2. verificar si texto, universo visual e índice visual están listos
3. ejecutar una consulta MCP apropiada para ese estado
4. mostrar resultados junto con procedencia y alcance efectivo

Esto hace que la demostración sea más robusta. Cuando algo falta, el sistema bloquea y explica en
lugar de improvisar una respuesta como si el estado local estuviera completo.

## 13. Estado listo para consulta

El sistema distingue entre tener código implementado y tener estado local suficiente para consultar.
Para responder una consulta no alcanza con que exista una función. También tienen que existir los
datos, el índice o el corpus correspondientes.

```mermaid
flowchart LR
    DB[SQLite lista] --> Ready{¿Consulta posible?}
    TXT[Índice textual listo] --> Ready
    UNI[Universo visual definido] --> Ready
    IMG[Corpus visual cacheado] --> Ready
    IDX[Índice visual listo] --> Ready
    Ready -- Sí --> Run[Ejecutar consulta]
    Ready -- No --> Block[Bloquear y explicar qué falta]
```

Por eso se mantienen señales explícitas para:

- base SQLite
- índice semántico de texto
- universo de imágenes
- corpus cacheado
- índice de imágenes

Esta separación evita errores silenciosos y hace más simple explicar por qué una consulta puede o no
puede ejecutarse en un momento dado.

### 13.1 Estado listo como parte del diseño

En este proyecto, el estado listo no es un detalle operativo secundario. Es parte de la
arquitectura porque condiciona el comportamiento de todas las interfaces. La web y MCP, por
ejemplo, no intentan “arreglar” el estado por detrás. Primero verifican si pueden consultar y, si
no, bloquean y explican.

## 14. Limitaciones actuales

El sistema funciona, pero tiene límites claros.

### 14.1 No está pensado como producto final

La arquitectura prioriza operación local, trazabilidad y facilidad de demostración. No prioriza
escala, multiusuario ni alta disponibilidad.

### 14.2 La búsqueda visual depende del corpus local

Si un set no forma parte del universo de imágenes, sus cartas no aparecen en la búsqueda visual. No
es un fallo del índice. Es una consecuencia directa del alcance elegido.

### 14.3 La búsqueda semántica es aproximada

Los vectores permiten recuperar por similitud, pero no garantizan coincidencias perfectas. Pueden
aparecer falsos positivos o resultados solo parcialmente relevantes.

### 14.4 El soporte de formatos de imagen es acotado

Para la demostración se aceptan principalmente `JPEG` y `PNG`. Otros formatos, como `.heic`,
quedan fuera por simplicidad y por evitar problemas de decodificación local.

### 14.5 La cobertura visual no es uniforme

No todas las cartas que aparecen en resultados textuales tienen imágenes locales cacheadas. Cuando
eso ocurre, la interfaz debe mostrarlo como ausencia de caché y no como error de búsqueda.

### 14.6 La evaluación todavía es parcial

El sistema ya permite comparación de consultas y mediciones básicas, pero aún no tiene una
evaluación amplia y sistemática para todas las modalidades de recuperación.

## 15. Trabajo futuro

Las extensiones más razonables del proyecto se agrupan en cuatro líneas.

### 15.1 Calidad de recuperación

- ampliar benchmarks de búsqueda textual y visual
- analizar falsos positivos y falsos negativos con más sistematicidad
- ajustar mejor umbrales como `min_score`

### 15.2 Experiencia de uso

- unificar mejor la experiencia entre búsqueda textual y visual
- mejorar controles de modo, alcance y explicación
- mostrar con más claridad por qué un resultado fue recuperado

### 15.3 Corpus visual

- ampliar la cantidad de sets cacheados
- mejorar la administración del universo de imágenes por defecto
- estudiar estrategias de indexado incremental más finas

### 15.4 Interfaces y recuperación multimodal

- comparar distintos modelos de embedding
- explorar mejores representaciones textuales para cartas
- extender MCP con más herramientas de diagnóstico y demostración

## 16. Conclusión

ScrAIFall organiza un problema heterogéneo —texto estructurado, búsqueda semántica y recuperación
visual— en una arquitectura relativamente simple de operar.

La base del sistema es una división clara de responsabilidades:

- SQLite para estado estructurado
- ChromaDB para vectores
- sistema de archivos para imágenes cacheadas
- una capa de recuperación común para coordinar esas piezas
- varias interfaces locales sobre la misma capa de recuperación

El valor del proyecto no está solo en que cada pieza funcione por separado. Está en que esas piezas
forman un sistema coherente: cada capa resuelve un problema propio (§5.2), el estado necesario para
consultar es explícito (§13) y MCP expone esa misma coherencia sin sincronizar ni reconstruir nada
por detrás (§12.3).
