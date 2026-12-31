# Del calendario de Ops a Metricool: programar, vigilar y corregir

Plan para que el equipo de social media programe el mes de una marca desde Ops, sin copiar y pegar,
y para que toda publicación programada quede vigilada hasta que esté en la red.

Estado: **etapas 1, 2 y 3 construidas en la rama, sin desplegar** (sección 9). En Metricool solo se escribieron publicaciones de prueba en una
cuenta propia, ya borradas y sin que saliera ninguna (sección 9, etapa 0). Este repositorio es público, así que los casos van sin el nombre del cliente.

El borrador lo revisaron dos agentes: uno en el papel de social media y otro buscando cómo hacerlo fallar.
Sus observaciones ya están incorporadas.

---

## 1. Resumen

1. **Hoy Ops y Metricool no dicen lo mismo.** En una marca se compararon 5 reels de diciembre y los 5
   tienen otra hora en Metricool. Uno salió mientras en Ops seguía esperando la aprobación del cliente.
2. **El texto de Ops no se puede mandar tal cual.** Trae rótulos («copy:», «link:»), el link de Drive y, en
   algunas marcas, el guion entero. Hace falta un copy final limpio y separado (4.1).
3. **La mitad de las fallas son de conexión, no de contenido**, y se repiten: una marca falló en 4 fechas
   por la misma cuenta desconectada. Se pueden ver antes (2.2).
4. **El flujo**: elegir → revisar → confirmar → ver el resultado. Ops comprueba en Metricool que quedó
   cargado lo mismo que se revisó, y sigue mirando hasta que sale.
5. **Editar o eliminar algo programado** avisa y se hace primero en Metricool. Si Metricool no confirma,
   Ops no cambia.

### Qué se puede garantizar y qué no

No se puede prometer que nunca falle una publicación: Instagram, TikTok y Metricool fallan por su cuenta.
El sistema sí garantiza estas cinco reglas, y cada una se prueba:

1. Nada sale desde Ops sin que una persona lo haya revisado.
2. Lo que está en Metricool es igual a lo revisado, comprobado leyéndolo de vuelta.
3. Ops nunca reenvía ante la duda. Frena, busca y pregunta.
4. Toda publicación está siempre en un estado conocido. «No sé» también es un estado, y avisa.
5. Ninguna falla es silenciosa: le llega a una persona con nombre, con qué hacer.

---

## 2. Qué pasa hoy

Se leyeron las 2.012 publicaciones cargadas en Metricool con fecha entre el 1/7/2026 y el 17/1/2027, de
43 marcas, y el calendario de Ops de tres clientes.

### 2.1 Cómo trabaja el equipo

| Qué                | Dato                                                                                           |
| ------------------ | ---------------------------------------------------------------------------------------------- |
| Volumen            | De 83 a 130 publicaciones por semana desde noviembre. 464 en diciembre                         |
| Tipos              | 852 historias (42 %), 631 reels, 370 posts y carruseles de Instagram                           |
| Redes              | Instagram casi siempre. 470 (23 %) van a más de una red, sobre todo Instagram + TikTok         |
| Anticipación       | Mediana: casi 3 días. 650 (32 %) se cargan con menos de 24 horas                               |
| Último momento     | 254 (13 %) se cargan con menos de 1 hora. **172 son reels, posts o TikTok**, solo 82 historias |
| Horario            | 541 (27 %) a las 10, sin relación con la audiencia de cada marca                               |
| Fuera de horario   | 771 salen en fin de semana o desde las 18                                                      |
| Portada            | 326 de 631 reels salen sin portada elegida                                                     |
| Historias en serie | 156 historias llevan entre 2 y 5 archivos                                                      |
| Edición posterior  | En una muestra de 120, unas 30 se volvieron a guardar después de crearse                       |
| Borradas           | 50 desde el 1/11, casi todas antes de salir                                                    |

**Consecuencia:** el flujo tiene que servir para cargar un mes entero y también para «este reel sale en 20
minutos». Las historias son casi la mitad del trabajo: se cargan en grupo y sin pasos de más.

### 2.2 Qué falló

34 envíos con error sobre 2.317 terminados (1,5 %), en 30 publicaciones. 12 de esas 30 fueron de noche o en
fin de semana.

| Causa                                                   | Envíos | ¿Se detecta antes?                                           |
| ------------------------------------------------------- | ------ | ------------------------------------------------------------ |
| Cuenta desconectada o sin permiso                       | 17     | La repetición, sí. La primera vez, a confirmar en la etapa 0 |
| TikTok no permite publicar como «público» en esa cuenta | 3      | Sí, Metricool informa las opciones                           |
| El archivo no se pudo procesar o desapareció            | 9      | En parte: revisando formato y peso                           |
| Falla de la red o de Metricool sin explicación          | 5      | No. Hay que verificar y volver a intentar                    |

- **Se repiten porque nadie se entera.** Una marca falló 4 veces en noviembre por la misma desconexión.
  Otra, 4 veces en diciembre por el mismo permiso.
- **Un «error» puede ser falso.** Un TikTok figura con error y está publicado a la hora prevista.
  Reintentar sin mirar lo habría duplicado.
- **Un «publicado» puede ser falso.** En 7 historias que se terminaban a mano, Metricool puso «publicado»
  al mandar el recordatorio al celular. Se distinguen porque no traen el id del posteo.
- **Un «publicado» sin link puede ser real.** 16 TikToks automáticos salieron y no traen link, pero sí id.
- **Pendientes olvidados.** 3 quedaron en borrador y su fecha pasó.
- **Repetidas.** 9 textos salieron dos veces en la misma red; 3 de ellos el mismo día.

### 2.3 El criterio que se pierde al automatizar

Esto lo resuelve hoy la persona mientras pega, y nadie lo tiene escrito:

| Lo que hace la persona                             | Cómo queda cubierto                                              |
| -------------------------------------------------- | ---------------------------------------------------------------- |
| Saca «copy:», «link:» y el link de Drive           | Copy final separado, y bloqueo si quedó algo de eso (4.1, 5)     |
| Nota un `@[creadora]` o un `[línea]` sin completar | Bloqueo                                                          |
| Nota que el video no es el del copy                | Revisión con el video al lado, y segunda mirada (4.4)            |
| Mira qué cuadro queda de portada                   | Portada obligatoria: sin elegirla no se programa                 |
| Sabe que el cliente pidió un cambio por WhatsApp   | Nota de la marca y pedidos abiertos, a la vista al revisar (3.6) |
| Corre la hora si hay otra cosa ese día             | Aviso por cercanía con otra publicación                          |
| No publica un chiste el día de una tragedia        | Pausar marca o pausar todo (3.5)                                 |

---

## 3. Cómo lo ve el equipo

Regla del repo: cada pantalla copia la existente más parecida, sin clases ni estilos nuevos.

### 3.1 Programar el mes

Botón **Programar** en el calendario de la marca y en Mis marcas. Base: `import-modal.tsx` (pasos) y
`publish-modal.tsx` (lista con selección y avisos).

**Paso 1. Elegir.** Las publicaciones del mes en tres grupos, con lo listo ya marcado:
«18 listas · 4 para corregir · 3 esperan al cliente».

**Paso 2. Revisar de a una**, como el cliente revisa los guiones. A la izquierda la publicación como se va a
ver en la red, con el video reproducible y su portada, que es obligatoria; a la derecha fecha, hora, redes y copy, todo editable
ahí. Cada problema aparece al lado del campo que lo causa.

- **«Está bien»** (⌘ Enter) acepta la publicación con sus avisos y pasa a la siguiente. No hay una casilla
  por cada aviso: si hay que tildar todo, se tilda sin leer.
- Se puede cortar y seguir después.
- Si TikTok lleva otro texto, se ve en su pestaña. Si no, dice «igual que Instagram».
- Se puede reemplazar el video y conservar lo demás, o subir uno que llegó por WhatsApp sin pasar por Drive.

**Paso 3. Confirmar.** Un resumen corto: marca, @cuenta de destino, «18 publicaciones, 26 envíos, la primera
mañana 23/12 a las 10:00».

**Paso 4. Resultado.** Cada envío pasa de «Enviando» a «Programada» recién cuando Ops lo leyó de vuelta. Se
puede cerrar la ventana: sigue solo y avisa al terminar. Lo que falló queda arriba con **Corregir** y no
frena al resto.

### 3.2 Los dos caminos rápidos

**Sale ya.** El mismo botón en el detalle de una publicación abre directo el paso 2. Sirve para reels, posts,
TikTok e historias. Se bloquea solo lo que haría fallar la publicación; la segunda mirada corre después de
programar, para no hacer esperar.

**Historias en grupo.** Se arrastran los archivos sobre un día del calendario y se crean las historias. Con
12 archivos se reparten las fechas en un paso, y se eligen cuáles van juntas en una misma serie. Se revisan
en una grilla de miniaturas con hora y cuenta, y «Aprobar todas».

### 3.3 Página «Programación»

Pestaña nueva en el proyecto de la marca, y la misma vista para todas las marcas en Mis marcas (hoy
`cm-board.tsx` muestra números de ejemplo; pasan a ser reales).

1. **Requiere tu atención**, arriba: fallas, dudas, cambios hechos por fuera y cuentas desconectadas,
   ordenado por lo que sale antes. Cada fila dice qué pasó, qué hacer y tiene el botón para hacerlo.
2. **Calendario** con el estado de cada publicación. Una sola tarjeta por publicación, aunque vaya a tres
   redes: un cambio se aplica a todas, y avisa si una quedó distinta.
3. **Última comprobación: hace 3 min.** Pasados 20 minutos se pone en rojo.
4. **Dónde se programa esta marca**: «desde Ops» o «directo en Metricool», mientras dure el pase.

En el celular tiene que servir para lo urgente: ver la falla, frenar, corregir el copy y reprogramar.

### 3.4 Estados

| Estado                | Significa                                                               | En el calendario      |
| --------------------- | ----------------------------------------------------------------------- | --------------------- |
| Sin programar         | No se mandó                                                             | Como hoy              |
| Enviando              | En camino. A los 5 minutos sin respuesta pasa a «Sin confirmar»         | Reloj                 |
| **Programada**        | Está en Metricool y coincide con lo revisado                            | Candado               |
| Pausada               | Se frenó desde Ops y no va a salir                                      | Pausa                 |
| Publicando            | Llegó la hora                                                           | Reloj                 |
| **Publicada**         | Metricool dice publicado y trae el id del posteo                        | Tilde, abre el posteo |
| Publicada, falta link | Salió y Metricool no trae el link. No es una falla ni ofrece reintentar | Tilde                 |
| Publicar a mano       | Le toca a una persona desde el celular                                  | Mano                  |
| **Con problema**      | Falló o cambió algo; hay acción                                         | Triángulo rojo        |
| Sin confirmar         | No se sabe si entró o salió. Ops averigua y no reenvía                  | Triángulo amarillo    |
| Cancelada             | Se sacó de Metricool y se comprobó                                      | Sin marca             |

El estado es **por red**: Instagram puede estar publicada y TikTok con problema.

### 3.5 Editar, frenar o eliminar algo programado

| Acción                                     | Qué pasa                                                                                                                                   |
| ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------ |
| Cambiar fecha u hora, también arrastrando  | «Está programada en Instagram y TikTok. Se va a reprogramar para el 24/12 a las 18:00.» → Reprogramar / Volver                             |
| Mover una semana entera                    | Una sola confirmación, con la lista de lo que cambia                                                                                       |
| Cambiar copy, video, portada o redes       | «Se va a actualizar en Metricool.» Vuelve a pasar por los controles                                                                        |
| **Cambio urgente** (falta menos de 1 hora) | Editar y guardar. Responde «Metricool ya tiene el texto nuevo» o «No entró: abrilo acá». El motivo se pide después                         |
| **Frenar ya**                              | Siempre disponible hasta que sale. Cancela y comprueba                                                                                     |
| **Eliminar o archivar**                    | «Se va a cancelar en Metricool y no va a salir.» → Cancelar publicación y eliminar / Volver                                                |
| Pasarla a un estado cancelado o descartado | Es lo mismo que eliminar: avisa y cancela                                                                                                  |
| Eliminar varias                            | Lista cuáles están programadas y cuáles no                                                                                                 |
| Eliminar una ya publicada                  | No se puede. Explica que sigue en la red y da el link. Se puede archivar                                                                   |
| Faltan menos de 5 minutos                  | Ya no se edita, porque Metricool puede estar procesándola. Se puede **frenar**, con el aviso «puede salir igual», y Ops comprueba qué pasó |
| **Pausar marca / Pausar todo**             | Frena todo lo futuro, incluido lo cargado directo en Metricool. Al reanudar, lo que ya se pasó de fecha pide una nueva                     |

**Orden: primero Metricool, después Ops.** Si Metricool no confirma, en Ops no cambia nada y se dice por qué.
Así Ops nunca muestra como cancelado algo que va a salir.

### 3.6 Cuando no está la persona de siempre

- **Nota de la marca**: quién aprueba, qué evitar, pedidos abiertos. Se ve al revisar.
- **Cubre**: «X cubre a Y del 2 al 15». Durante esos días le llegan los avisos y el resumen.
- **Guardia** de noche y fin de semana, y un resumen los viernes con lo que sale hasta el lunes.
- **Reconectar una cuenta** casi siempre depende del cliente: el aviso trae el mensaje y el link listos para
  mandarle.

---

## 4. Cómo funciona por dentro

### 4.1 Ficha de publicación

Lo que se publica deja de salir de la descripción. Cada publicación tiene una ficha: copy final en texto
plano, copy propio por red si hace falta, redes, formato, hora, archivos en orden, portada, primer
comentario y colaboradores.

- **Se completa sola la primera vez.** Si hay guion, usa su casilla Copy. Si no, toma la descripción, saca
  los rótulos y los links de Drive, y muestra el antes y el después para confirmar.
- Si la descripción tiene un guion adentro (Hook, Desarrollo, Cierre), toma solo lo que sigue a «Copy» y
  pide confirmación.
- El cliente aprueba **esa** ficha en el portal: lo que ve es lo que sale.

### 4.2 Un envío por red

Una publicación para Instagram y TikTok son **dos** publicaciones en Metricool, y una sola tarjeta en Ops.
Así se corrige, cancela o reintenta una sin tocar la otra. Con una compartida, reintentar TikTok cuando
Instagram ya salió arriesga duplicar. El costo es ver más filas en el calendario de Metricool.

### 4.3 Qué se aprobó

Hoy la aprobación del cliente no guarda qué aprobó: si después se cambia el copy, sigue aprobado. Al aprobar
se guarda una huella del copy, los archivos (md5 de Drive), la fecha y las redes. Al programar:

| Situación                             | Qué hace                                                                               |
| ------------------------------------- | -------------------------------------------------------------------------------------- |
| Aprobada y sin cambios                | Lista                                                                                  |
| Aprobada y después cambió             | Muestra la diferencia: volver a mandar al cliente, o confirmar con motivo              |
| Cambio urgente sobre algo aprobado    | Entra, y el motivo se completa después. Hasta entonces queda en «Requiere tu atención» |
| La marca usa el portal y no la aprobó | Bloquea, salvo «El cliente aprobó por fuera» con quién y cuándo                        |
| La marca no usa el portal             | Basta la revisión del equipo, que queda registrada                                     |

### 4.4 Segunda mirada

Además de los controles fijos, un modelo mira cada publicación. Recibe lo mismo que tendría una persona: el
copy, cuadros del video y su portada, la fecha con feriados, el guion, los comentarios del cliente, la nota
de la marca y las últimas publicaciones. La pregunta es simple: «¿Publicarías esto así? ¿Qué te llama la
atención?».

**Solo avisa: nunca corrige, bloquea ni aprueba.** Cubre lo que una regla no ve: el video es de otro
producto, el copy dice «mañana» y sale hoy, el precio no coincide con la placa. Antes de activarla se mide
contra el historial. Si avisa en más de 1 de cada 10, no se activa: el equipo dejaría de leerla.

### 4.5 Enviar sin duplicar

Metricool no tiene clave contra duplicados. Probado: dos envíos iguales crean dos publicaciones, también con
el mismo `jobId`, y no acepta un `uuid` propio al crear. El orden es:

1. **Se guarda la intención** en Ops, con un bloqueo por **red y @cuenta**, no por marca: hay sucursales que
   comparten la misma cuenta de TikTok. Dos clics o dos personas son un solo envío.
2. **Se comprueba la cuenta.** El @ de esa red en Metricool tiene que ser el que se vinculó. Si alguien
   conectó otra cuenta, frena.
3. **Se sube el archivo una vez por envío** y su dirección final (`convertedFileUrl`, que se conserva igual al
   leer) se guarda **antes** de crear. Instagram y
   TikTok suben cada uno el suyo. Un reintento usa la dirección guardada y nunca vuelve a subir.
4. **Se busca** si ya existe: misma cuenta, red y dirección. Sin archivo, se compara fecha, tipo y texto.
   Nunca se vincula una publicación que ya pertenece a otro envío.
5. **Se crea**, con la zona horaria de Argentina escrita.
6. **Se lee de vuelta** y se compara todo: fecha y zona, texto, cantidad y orden de archivos, tipo, portada,
   red, colaboradores, **publicación automática activada, que no sea borrador ni espere aprobación, y la
   privacidad de TikTok**. Un borrador figura con estado «pendiente», igual que una programada: hay que mirar
   el campo `draft`. Sin esos últimos, algo «cargado bien» termina en un recordatorio al celular.
7. **Si se corta la respuesta al crear, no se reenvía.** Queda «Sin confirmar» y se busca dos veces, con unos
   minutos entre ambas. Si aparece, se vincula. Si no aparece, decide una persona. El aviso sale antes de la
   hora de publicación.

### 4.6 Editar y cancelar sin pisar a nadie

- **La publicación se sigue por su `uuid`, no por el id.** Cada edición completa le cambia el id y el anterior
  deja de existir; el `uuid` se mantiene. Quien guarde solo el id la da por borrada después de la primera
  edición, y sigue viva.
- **Fecha y hora**: Metricool permite cambiar solo eso, sin tocar el resto ni el id.
- **Lo demás** exige mandar la publicación completa. Se lee, se compara con la última copia guardada y, si
  alguien la tocó en Metricool, **frena y muestra la diferencia**. Si no, se devuelve el mismo objeto con el
  cambio puesto. Un campo que no se manda se borra (primer comentario, texto alternativo y tipo), y 551
  publicaciones traen datos que la documentación no menciona.
- **Escribir con un id viejo da error 404.** Sirve de freno si otro la editó en el medio: se busca por `uuid`,
  se relee y se compara.
- **Antes de escribir** se mira el estado. Si está publicando o publicada, no se edita: podría salir otra vez.
- **Cancelar**: se mira el estado, se borra, y se comprueba por `uuid` en la lista de eliminadas y en el
  calendario. Un 404 al borrar **no** significa cancelada: puede ser un id viejo. Se sigue mirando hasta
  4 horas después de su hora, porque en Metricool se puede borrar algo que ya salió, o restaurar lo borrado.

### 4.7 Vigilancia

Metricool no avisa a sistemas externos, así que Ops pregunta.

| Cuándo             | Qué comprueba                                                                                                         |
| ------------------ | --------------------------------------------------------------------------------------------------------------------- |
| Cada hora          | Todo lo futuro: que exista, siga igual y apunte a la misma @cuenta                                                    |
| Cada 5 minutos     | Lo que sale en las próximas 2 horas o salió en las últimas 4, incluido lo cancelado                                   |
| Cada 5 minutos     | Envíos trabados en «Enviando» (etapa 3)                                                                               |
| +10 min de la hora | Si no salió, lo muestra. Hasta 30 minutos de demora es normal                                                         |
| +30 min            | Avisa a la persona encargada                                                                                          |
| +3 h               | Según su centro de ayuda, Metricool deja de intentar. «No salió»: se cancela, se comprueba y recién ahí se reprograma |
| 9:00 de cada día   | Resumen por persona: qué sale hoy, qué falta, qué cuenta está caída                                                   |
| Viernes            | Lo que sale hasta el lunes y quién está de guardia                                                                    |
| Cada 5 minutos     | Qué redes tiene conectadas cada cuenta y con qué @. Avisa si hay algo programado que dependa de eso                   |

- **Si falla una conexión, todas las publicaciones futuras de esa cuenta** se marcan en riesgo en el momento.
  Eso habría cortado las repeticiones de 2.2.
- **«No está» no prueba que la borraron.** Se busca por `uuid` en el calendario y en la lista de eliminadas.
  Si desaparecen muchas
  a la vez, se trata como una caída de Metricool y no se toca nada.
- **Mira aunque el item no exista** o la marca esté archivada: lo programado puede salir igual.

### 4.8 Avisos

Todo se ve en Programación. Por mail va sólo lo que hace daño si espera a que alguien entre (`BY_EMAIL`): falló, hay
que publicarla a mano ahora o se desconectó la cuenta. Le llega una vez al CM de la marca, o a quien lo cubre; sin CM,
a la estratega de Meraki; sin ninguno de los dos, a nadie (`who_answers`). Un aviso por problema, no uno por
publicación: si se cae una cuenta con 15 programadas, llega uno.

Ops no tiene hoy avisos push al celular. El canal de la guardia es una decisión (11).

### 4.9 Piezas

| Pieza                                                                                                 | Dónde                                                                                                                                                                                      |
| ----------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Cuenta de Metricool de la marca y @ de cada red                                                       | `ZilMetricoolAccount`, una por marca, compartida entre Meraki y Zil. Única en la base. **Hecha**                                                                                           |
| Copia de lo que hay en Metricool, por `uuid`                                                          | `ZilMetricoolPost`. Ops solo la lee, no la edita. **Hecha**                                                                                                                                |
| Avisos: qué pasó, quién lo tomó, si se resolvió                                                       | `ZilPublicationAlert`. **Hecha**                                                                                                                                                           |
| Quién cubre a quién y entre qué fechas                                                                | `ZilBrandCover`. **Hecha**                                                                                                                                                                 |
| `ZilPublication`: ficha y huella de lo aprobado                                                       | `db/models/zil_brand.py`                                                                                                                                                                   |
| `ZilPublicationTarget`: uno por red, con `uuid` e id de Metricool, estado, link y copia de lo enviado | ídem                                                                                                                                                                                       |
| `ZilPublicationEvent`: historial de quién hizo qué                                                    | ídem                                                                                                                                                                                       |
| Cliente de la API: única puerta de escritura                                                          | `utils/zil_metricool.py`. **Hecha**, lectura y escritura. Sin `METRICOOL_SEND=1` no escribe                                                                                                |
| Vigilancia y avisos; después revisión, envío, comparación y cancelación                               | `utils/zil_publications.py` (vigilancia), `zil_publication_sheet.py`, `zil_publication_rules.py`, `zil_publication_send.py` y `zil_publication_guard.py`. **Hechas**                       |
| Tareas                                                                                                | `bgtasks/zil_publication_task.py`, registradas en `CELERY_IMPORTS`: una cada 5 minutos, que cada hora lee todo, y el resumen de las 9:00. **Hechas**                                       |
| Cola propia, para no frenar mails                                                                     | Opcional: `PUBLICATIONS_QUEUE` y **un servicio nuevo** que la atienda. Sin la variable usa la cola común                                                                                   |
| Vigía externo                                                                                         | La vigilancia anota cuándo terminó bien (`ZilJobBeat`) y las páginas avisan si se atrasa. **Falta** que Zil Workspace, que es otro repositorio, lea esa marca y avise si Ops entero se cae |
| Clave                                                                                                 | `METRICOOL_KEY` y `METRICOOL_USER_ID`, variables de entorno del servidor. Nunca llegan al navegador ni a los logs. Sin ellas, la integración queda apagada                                 |

- **El envío no depende del item.** Guarda el id del item como dato suelto, con una copia de lo enviado. Con
  una relación común, al borrar el item Ops perdería el rastro de algo que todavía puede salir.
- **Vincular una marca con su cuenta es solo de admins del workspace.** Una clave abre las 43 cuentas, y hoy
  cualquier miembro del proyecto puede editar la pestaña Marca: podría apuntarla a la cuenta de otro cliente.

**Dónde va la protección.** En Ops no hay un punto único por el que pase todo cambio. Hay que cubrir:

- Los dos serializers de items (web y API), con el patrón de `unsent_review_error`.
- Las vistas de eliminar, eliminar varias, archivar, archivar varias, fechas en lote, links y adjuntos.
- Guardar, descartar, reenviar y borrar guiones (`zil_scripts.py` cambia el estado directo), borrar tandas,
  restaurar de la papelera y cambiar los estados modelo.
- **El portal del cliente**: hoy «Deshacer» funciona 10 minutos aunque la publicación ya haya salido, y la
  devuelve a «Aprobación cliente». Con un envío hecho, se rechaza y se avisa al equipo.
- La vigilancia atrapa lo que se escape por otro lado.

---

## 5. Controles antes de programar

**Metricool no avisa.** Programada de verdad, aceptó un copy de 2.300 caracteres, uno vacío, 31 hashtags, un
link roto, una imagen como reel y una red que la marca no tiene conectada. Las dejó «pendientes», como si
fueran a salir. El control tiene que estar entero en Ops.

**Bloquea** = va a fallar o va a salir mal. **Avisa** = se ve al lado del campo y se acepta con «Está bien».

| Control                                                                         | Efecto                                                                                   |
| ------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| Marca sin cuenta vinculada, red sin conectar, o @ distinto del vinculado        | Bloquea                                                                                  |
| Sin fecha, sin hora, o fecha pasada                                             | Bloquea                                                                                  |
| Sin red o sin formato, o dos formatos                                           | Bloquea                                                                                  |
| Sin copy, salvo historias                                                       | Bloquea                                                                                  |
| Sin archivo, link vacío, o Drive que no abre                                    | Bloquea                                                                                  |
| Quedó «copy:», «link:», un link de Drive, `[algo]`, `@[algo]` o parte del guion | Bloquea                                                                                  |
| Copy más largo que lo que acepta la red                                         | Bloquea                                                                                  |
| Video fuera de duración, peso o formato de la red                               | Bloquea; se convierte solo si no pierde calidad visible                                  |
| Carrusel de más de 10, o de un solo archivo                                     | Bloquea                                                                                  |
| TikTok que no permite «público» en esa cuenta                                   | Bloquea y explica                                                                        |
| Mismo archivo o mismo copy ya programado o publicado en esa @cuenta             | Bloquea, salvo «Es una repetición a propósito». En historias, solo avisa                 |
| Cambió después de la aprobación                                                 | Ver 4.3                                                                                  |
| Más de 5 hashtags en Instagram (pasó en 23)                                     | Avisa: las fuentes no coinciden (12)                                                     |
| Otro post o reel de la misma cuenta a menos de 1 hora (13 casos en Instagram)   | Avisa. No cuenta historias ni la misma pieza en otra red                                 |
| El copy termina en una palabra cortada o deja un paréntesis abierto             | Avisa                                                                                    |
| Una mención que no existe                                                       | Avisa, si la etapa 0 confirma que se puede consultar                                     |
| Reel sin portada elegida                                                        | Bloquea. Se elige un cuadro del video o se sube una imagen; TikTok usa siempre un cuadro |
| Video horizontal en reel o historia                                             | Avisa                                                                                    |
| Segunda mirada (4.4)                                                            | Avisa                                                                                    |
| Feriado o madrugada                                                             | Dato junto a la fecha                                                                    |
| Imagen PNG (267 casos)                                                          | Convierte a JPG                                                                          |

---

## 6. Escenarios

### 6.1 Antes y durante el envío

| #   | Qué pasa                                                | Qué hace el sistema                                                  |
| --- | ------------------------------------------------------- | -------------------------------------------------------------------- |
| 1   | Falta fecha, hora, red, copy o video                    | Queda en «para corregir», editable ahí mismo                         |
| 2   | El copy tiene restos internos                           | Bloquea y los marca en el texto                                      |
| 3   | El video es de otra publicación                         | Se ve en la revisión; archivo repetido bloquea; segunda mirada avisa |
| 4   | Reemplazaron el archivo en Drive después de aprobar     | La huella no coincide: vuelve a revisión                             |
| 5   | Se van los permisos de Drive de quien pegó el link      | Prueba con otra persona de la marca; si no, pide el archivo          |
| 6   | El cliente manda el video final por WhatsApp            | Se sube a la ficha y reemplaza al de Drive                           |
| 7   | Carrusel con el orden mal o un archivo de más           | El orden se arrastra y la cantidad se ve en la revisión              |
| 8   | Vinculan la marca a la cuenta de otra                   | Solo admins; muestra logo y @, y no se repite entre marcas           |
| 9   | Dos sucursales comparten una cuenta (pasa hoy)          | Bloqueo y control de repetidos por @cuenta                           |
| 10  | Reconectan en Metricool otra cuenta de Instagram        | El @ no coincide: frena los envíos y marca en riesgo lo futuro       |
| 11  | Dos personas programan a la vez                         | Un solo envío; la segunda ve quién lo está haciendo                  |
| 12  | Alguien edita mientras se envía                         | Se envía lo revisado; la edición espera y pregunta                   |
| 13  | Metricool no responde                                   | Repite las lecturas. Crear no se repite                              |
| 14  | Se corta justo al crear                                 | «Sin confirmar» (4.5, punto 7)                                       |
| 15  | Se cae Ops o el worker en la mitad                      | A los 5 minutos pasa a «Sin confirmar». No vuelve a crear sola       |
| 16  | Metricool acepta pero descarta un archivo o cambia algo | La lectura de vuelta lo ve, frena esa publicación y avisa            |
| 17  | Queda cargada con publicación automática apagada        | La lectura de vuelta lo ve: no es «Programada»                       |
| 18  | Entran 20 y fallan 3                                    | Las 20 quedan; las 3 arriba con su motivo                            |
| 19  | Pasa la hora mientras se corregía                       | Vuelve a pedir hora. Nunca publica «ahora» por su cuenta             |
| 20  | Faltan 20 minutos                                       | Camino «Sale ya»; si no llega a comprobarse, lo dice                 |
| 21  | La clave de Metricool venció o cambió el plan           | Frena los envíos y avisa a los admins, una vez                       |
| 22  | Límite de llamadas de Metricool                         | Espacia los envíos y prioriza lo que sale antes                      |

### 6.2 Ya programada

| #   | Qué pasa                                                  | Qué hace el sistema                                                                |
| --- | --------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| 23  | Cambian fecha, copy o video en Ops                        | Avisa y lo cambia primero en Metricool                                             |
| 24  | Encuentran un error a minutos de salir                    | Cambio urgente, o Frenar ya (3.5)                                                  |
| 25  | La eliminan o archivan en Ops                             | Avisa, cancela, comprueba y recién borra                                           |
| 26  | Metricool no confirma la cancelación                      | No se borra en Ops; queda en rojo hasta resolverse                                 |
| 27  | La borran por API, MCP o un agente                        | Se rechaza con el motivo: requiere una persona                                     |
| 28  | Borran una tanda, un guion o un item padre                | Se frena y lista las programadas                                                   |
| 29  | Descartan el guion o la pasan a un estado cancelado       | Pregunta y cancela en Metricool                                                    |
| 30  | El cliente pide cambios                                   | Pregunta al equipo si pausar. Con menos de 24 h, aviso urgente                     |
| 31  | El cliente toca «Deshacer» después del envío              | No se deshace solo: avisa al equipo, que decide si frenarla                        |
| 32  | La editan en Metricool                                    | Muestra la diferencia: «Traer a Ops» o «Volver a lo de Ops»                        |
| 33  | La editan en Metricool y en Ops a la vez                  | Ops relee antes de escribir, frena y muestra las dos                               |
| 34  | La borran en Metricool                                    | Comprueba por `uuid` que esté eliminada, y no solo editada: reprogramar o cancelar |
| 35  | Restauran en Metricool algo cancelado                     | Avisa que va a salir y ofrece cancelarla de nuevo                                  |
| 36  | La pasan a borrador en Metricool                          | Avisa: así no va a salir. No avisa si la pausó Ops                                 |
| 37  | Cargan algo a mano en Metricool                           | Aparece como «Cargada por fuera», para vincular. Hoy hay 161 futuras               |
| 38  | Duplican un item programado                               | La copia nace sin programar                                                        |
| 39  | Restauran de la papelera de Ops                           | Vuelve sin programar y lo dice                                                     |
| 40  | Se desconecta la cuenta                                   | Marca en riesgo todo lo futuro, con el mensaje listo para el cliente               |
| 41  | Cambian la cuenta de la marca con cosas programadas       | No deja hasta cancelarlas o moverlas                                               |
| 42  | Quitan una red                                            | Cancela solo esa                                                                   |
| 43  | Las redes quedan con textos o fechas distintas sin querer | La tarjeta lo muestra                                                              |

### 6.3 A la hora de salir y después

| #   | Qué pasa                                                     | Qué hace el sistema                                                                                           |
| --- | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------- |
| 44  | Sale bien                                                    | Guarda el link y pasa a Publicado cuando salieron todas sus redes                                             |
| 45  | Sale en Instagram y falla en TikTok                          | Solo TikTok queda con problema. Se reintenta sin tocar Instagram, y lo confirma una persona                   |
| 46  | Se demora                                                    | Hasta 30 minutos, normal. Después avisa                                                                       |
| 47  | Metricool da error y en realidad salió (ya pasó)             | Antes de reintentar busca el posteo. Si no lo encuentra, igual pide mirar la cuenta: puede tardar en aparecer |
| 48  | Metricool dice publicado, hay id y no hay link               | «Publicada, falta link». Se puede pegar a mano                                                                |
| 49  | Metricool dice publicado y no hay id                         | Fue un recordatorio: «Publicar a mano»                                                                        |
| 50  | Error de conexión                                            | No reintenta: pide reconectar y frena las siguientes de esa cuenta                                            |
| 51  | Error pasajero                                               | Verifica que no salió y propone una hora nueva; confirma una persona                                          |
| 52  | Error de archivo                                             | Dice qué está mal y vuelve a la revisión                                                                      |
| 53  | Pasaron 3 horas sin salir                                    | Cancela, comprueba y ofrece reprogramar                                                                       |
| 54  | Falla una serie de historias a la mitad                      | Muestra cuáles salieron; la persona decide si sigue. No repite la serie entera                                |
| 55  | Historia con encuesta, link o música, o que comparte un reel | No se puede automatizar: «Publicar a mano», con aviso y tilde al terminar                                     |
| 56  | Nadie la publicó a mano                                      | Avisa a los 30 minutos y sube al Responsable                                                                  |
| 57  | Se descubre un error ya publicado                            | Desde Metricool no se corrige: da el link, guía y registra                                                    |
| 58  | La red saca el posteo por derechos o normas                  | No se detecta solo: la API de Metricool lo sigue dando por publicado                                          |
| 59  | La otra cuenta no aceptó la colaboración, o salió sin música | Lo pregunta en ese mismo control                                                                              |
| 60  | Falla de noche o en fin de semana                            | A la guardia                                                                                                  |

### 6.4 Marca, equipo y sistema

| #   | Qué pasa                                              | Qué hace el sistema                                                                    |
| --- | ----------------------------------------------------- | -------------------------------------------------------------------------------------- |
| 61  | Suspenden o dan de baja la marca                      | No cancela solo: pregunta qué hacer con lo programado                                  |
| 62  | Crisis o duelo                                        | Pausar marca o Pausar todo (3.5)                                                       |
| 63  | El CM se va o está de vacaciones                      | «Cubre a»; sin nadie, al Responsable y a los admins                                    |
| 64  | Una marca en Meraki y en Zil                          | Una sola cuenta; el control de repetidos cruza los dos proyectos                       |
| 65  | Renombran la etiqueta «Instagram»                     | La ficha guarda la red como dato, no por el nombre de la etiqueta                      |
| 66  | Guardar un guion borra la segunda red (hoy pasa)      | La red se lee de la ficha; se corrige `_sync_labels`                                   |
| 67  | La vigilancia se detiene                              | La página se pone en rojo y Zil Workspace avisa a los 20 minutos                       |
| 68  | Ops está caído y hay que publicar                     | Se carga directo en Metricool. Al volver aparece como «Cargada por fuera» y se vincula |
| 69  | Metricool caído varias horas                          | Avisa qué salía en ese rato. No interpreta la caída como borrado                       |
| 70  | Durante el pase, nadie sabe dónde se carga cada marca | Lo dice la página (3.3), y Ops no deja programar las que siguen en Metricool           |
| 71  | Cambia una regla de Instagram o TikTok                | Los límites están en un solo archivo, con fecha y fuente                               |
| 72  | Metricool cambia su API                               | La lectura de vuelta falla y frena; una prueba diaria lo detecta antes                 |
| 73  | Alguien sin permiso intenta programar                 | Solo admins y miembros del proyecto. Siempre queda quién fue                           |
| 74  | Hay que apagar la integración                         | Se dejan de **crear** envíos. Frenar, cancelar y vigilar siguen andando                |

---

## 7. Cambio en los estados

Hoy, cuando el cliente aprueba, la publicación pasa a **Programado** aunque no se haya programado nada, y el
cliente lee «Programada». Propuesta:

- Estado nuevo **Aprobado**, entre Aprobación cliente y Programado. Ahí llega lo que aprueba el cliente.
- El portal tiene que conocerlo: un estado que no reconoce se muestra como «En preparación» (`simple_status`),
  y el cliente creería que su aprobación no quedó.
- **Programado** y **Publicado** los pone el sistema, cuando lo comprobó en Metricool.
- Mover a mano a Programado abre «¿La programamos ahora?», como hoy hace Aprobación cliente.

---

## 8. Lo que no estamos usando

### 8.1 Pruebas A/B

| Prueba                                                                              | Cómo                                                                                                           | Se puede desde Ops                                                                                                               |
| ----------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| **Reels de prueba de Instagram**: se muestran primero a quienes no siguen la cuenta | El guion ya tiene ganchos A/B/C. Se graban dos, salen como prueba, a las 72 h se compara y el mejor va al feed | **Sí.** El equipo ya usó 2 (tipo `TRIAL_REEL`). Pide cuenta profesional pública y más de 200 seguidores; no admite colaboradores |
| Horario                                                                             | Mismo formato en dos horarios durante 4 semanas                                                                | Sí                                                                                                                               |
| Portada o primera línea                                                             | Comparar series parecidas, sin repetir el mismo reel                                                           | Sí, es orientativo                                                                                                               |
| Reels de página de Facebook, 2 a 4 versiones                                        | Función propia de Meta                                                                                         | Hay que integrarse directo con Meta                                                                                              |
| Título y miniatura en YouTube                                                       | Solo a mano en YouTube Studio; no sirve para Shorts                                                            | No                                                                                                                               |
| Anuncios                                                                            | Ya existe en Marketwise                                                                                        | Usarla con el gancho ganador                                                                                                     |

La primera es la que conviene: usa lo que el equipo ya escribe. Los resultados se pueden leer de Marketwise,
que guarda las métricas por día, y se cruzan por el link del posteo.

### 8.2 Funciones disponibles

Uso en las 2.012 publicaciones:

| Función                         | Uso | Para qué                                                   |
| ------------------------------- | --- | ---------------------------------------------------------- |
| Texto alternativo               | 0   | Accesibilidad y búsqueda. Se puede sugerir y confirmar     |
| Primer comentario               | 0   | Links y hashtags fuera del copy (no en reels ni historias) |
| Etiquetar cuentas en la imagen  | 0   | Alcance con proveedores y clientes                         |
| Etiquetar productos             | 0   | Marcas con tienda de Instagram                             |
| Ubicación                       | 1   | Gastronomía y locales                                      |
| Colaboradores                   | 14  | Suma la audiencia de la otra cuenta                        |
| Aviso de contenido hecho con IA | 0   | TikTok y Meta lo piden cuando corresponde                  |
| Etiquetas de Metricool          | 0   | Separar pilares y campañas en los informes                 |

### 8.3 Horarios

En una marca de gastronomía la mejor franja según Metricool es de 20 a 22. De sus publicaciones que no son
historias, 24 salieron a las 10 y 17 en esa franja. La revisión puede mostrar «tu mejor hora ese día: 20:00»
y aplicarla con un clic.

Dos marcas muy distintas reciben **exactamente el mismo** mapa de horarios: es una estimación general. Las dos
tienen Instagram conectado directo y no a través de Facebook, igual que otras 18. En esas, Ops no muestra
«mejor hora» hasta reconectarlas por Facebook, que además habilita música y competidores.

---

## 9. Orden de trabajo

Cada etapa se usa antes de pasar a la siguiente.

**0. Probar Metricool de verdad.** Hecha casi entera el 21/12/2026 en la cuenta propia ZIL LATAM, con
borradores y una publicación programada para diciembre de 2027. Se borró todo, no salió nada y el calendario
quedó igual que antes; en la lista de eliminadas y en el almacenamiento de Metricool quedan los rastros de prueba.

| Pregunta                               | Resultado                                                                                                                          |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| ¿Cambia el id al editar?               | Sí, en cada edición completa. El `uuid` no. Cambiar solo la fecha y restaurar conservan los dos                                    |
| ¿Editar sin mandar un campo lo borra?  | Sí                                                                                                                                 |
| ¿Se conserva la dirección del archivo? | Sí, también al editar y restaurar. El orden de 3, 4 y 11 archivos también                                                          |
| ¿Hay clave contra duplicados?          | No                                                                                                                                 |
| ¿Restaurar devuelve lo mismo?          | Sí, con su última versión                                                                                                          |
| ¿Cómo son los errores?                 | 400 con el campo y los valores válidos; 404 si no existe; 500 sin detalle con un link externo que no es un archivo, y no creó nada |
| ¿Descarta archivos sin avisar?         | Sí, en un caso: el mismo archivo repetido 3 u 11 veces quedó en 2. La lectura de vuelta lo ve                                      |
| Sin zona horaria                       | Usó la de la marca. Se manda siempre igual                                                                                         |
| ¿Se puede pausar y reanudar?           | Sí: pasar a borrador y volver a programar funciona. Cada paso cambia el id                                                         |
| ¿Controla el contenido al programar?   | No (sección 5). También deja reanudar un borrador con datos malos                                                                  |
| Texto alternativo                      | Tiene que haber uno por archivo; si la cantidad no coincide, rechaza la edición                                                    |

Falta:

- Si acepta programar sin archivo o con más de 10: la prueba se cortó antes, por el texto alternativo. No
  cambia el plan, porque Ops bloquea los dos.
- Qué hace al reanudar algo con la fecha vencida. No se prueba: podría publicarlo en el momento. Ops pide
  siempre una fecha nueva.
- Qué pasa al editar o borrar algo que está saliendo. Necesita una publicación real en una cuenta propia.
- Cómo se ve una cuenta desconectada antes de que falle. Los campos de vencimiento que trae cada marca hoy
  están vacíos.
- Si una edición hecha desde la web de Metricool también cambia el id.

**1. Ver.** Sin escribir en Metricool: vincular cada marca con su cuenta, leer lo programado, página
Programación, avisos, guardia, «cubre a» y Mis marcas con números reales. Ya sirve sola: las repeticiones de
2.2 se habrían visto acá.

Construida el 21/12/2026 en la rama `feat/metricool`, sin desplegar. Pasando diciembre real por la vigilancia
(43 cuentas), dio 11 avisos, ninguno falso. Para ponerla en marcha: cargar las dos variables de 4.9 en el
servidor y desplegar. Las marcas se vinculan solas (sección 10). Al vincular, lo que falló más
de 24 horas antes no avisa: se ve en la página, pero no manda mail.

**2. Preparar. Construida en la rama.** Ficha, copy final, controles, nota de la marca, huella de lo aprobado y estado Aprobado.

**3. Programar. Construida en la rama.** Probada contra un Metricool simulado y, el 22/12/2026, una vez contra
el real en la cuenta propia: un reel de 20 MB subido en 2 partes, programado con portada, leído de vuelta igual,
vigilado y cancelado, sin que saliera. Falta ver salir una publicación de verdad y probar las otras redes con el
envío de Ops. Para ponerla en
marcha: `METRICOOL_SEND=1` en el servidor, `python manage.py zil_seed_brand_content` para que las marcas que ya
existen tengan el estado Aprobado, y un admin elige marca por marca «Programar desde Zil Ops». Flujo guiado, «Sale ya», historias en grupo, envío, lectura de vuelta, protección al editar y
eliminar, frenar y pausar. Piloto con una marca propia, después dos clientes, una semana cada uno sin
diferencias, y el resto.

**4. Mejorar.** Segunda mirada, mejor horario, funciones de 8.2 y reels de prueba con ganchos A/B.

### Qué se prueba antes de abrir cada etapa

- Cada escenario de la sección 6 tiene su prueba, contra un Metricool simulado que corta, demora, miente y
  duplica.
- Cada camino de 4.9 que edita o borra tiene una prueba que confirma que no se saltea la protección.
- Ensayo con diciembre real: se arma lo que Ops habría mandado y se compara con lo que cargó el equipo.
- Interruptor general y por marca (escenario 74).

### Arreglos previos encontrados en la auditoría

1. **El control de links de Drive no corre en producción.** La tarea `check_portal_drive_links` falla cada 2
   horas por no estar registrada en `CELERY_IMPORTS`. Corregido en la rama; falta desplegarlo.
2. Guardar un guion elimina la segunda red de la publicación (`_sync_labels`).
3. El cliente puede deshacer su aprobación sobre algo que ya avanzó de estado (4.9).
4. Para revisar duración y formato de los videos falta `ffprobe` en la imagen del servidor.

---

## 10. Marcas sin par claro

Cada 5 minutos, Ops vincula sola toda marca activa sin cuenta cuyo nombre es el de una cuenta de Metricool, o
el de su usuario de Instagram o TikTok, o está dentro de él. Vincular es leer y vigilar: programar desde Ops
sigue apagado hasta que un admin lo prende. Quedan para una persona:

- La marca con dos cuentas posibles, o la cuenta con dos marcas posibles.
- La cuenta sin ninguna red conectada, hasta que se conecte.
- La marca que un admin desvinculó: no se vuelve a vincular sola.

## 11. Decisiones

Entre paréntesis, lo que asume el plan.

1. ¿Se crea el estado Aprobado? (sí)
2. ¿Quién puede programar? (admins y miembros del proyecto, como hoy para enviar al cliente)
3. ¿Se puede programar sin aprobación en el portal? (sí, dejando quién aprobó y cuándo)
4. Si el cliente pide cambios en algo programado, ¿se pausa solo? (no, pregunta; urgente con menos de 24 h)
5. ¿Se deja de cargar directo en Metricool? (sí, marca por marca, cuando la etapa 3 le funcione)
6. ¿Quién hace la guardia de noche y fin de semana? (el Responsable de cada marca)
7. ¿Por dónde le llega el aviso al celular? (mail; WhatsApp o push hay que sumarlos)

## 12. Fuentes

- Metricool: `app.metricool.com/api/openapi.json` y su centro de ayuda, leídos el 21/12/2026.
- Los límites de cada red salen de esas páginas y de las de Meta, TikTok y YouTube. En carruseles (10 o 20) y
  hashtags (5 o 30) las fuentes no coinciden: el carrusel usa el más bajo y los hashtags solo avisan.
- Los conteos salen de leer el planificador de Metricool y el calendario de Ops en esa misma fecha.
