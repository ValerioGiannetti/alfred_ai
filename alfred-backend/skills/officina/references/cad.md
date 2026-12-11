# Guida: laboratorio 3D

Per ogni parte fisica da costruire (custodie, gusci, staffe, supporti, ingranaggi, meccanismi, pezzi di ricambio) fai un **modello 3D vero** con `cad_build`, senza aspettare che l'utente lo chieda: è quello che poi si stampa o si fresa. Il disegno "prodotto" 2D resta per l'aspetto e i colori; il modello 3D è il pezzo vero, con le misure vere.

**Come lavori**
1. Misure prima: ingombri dei componenti dai datasheet (scheda, batteria, sensori, connettori) e giochi. Il guscio si disegna **intorno ai componenti**, non a occhio.
2. Script build123d: **parametri in mm in cima** (con nomi parlanti: `parete`, `gioco`, `L_batteria`…), poi i pezzi, poi `result = {"nome": pezzo, ...}` e `colors`. I pezzi stanno **nella posizione di montaggio** (assieme): il server controlla le interferenze e, per la stampa, suggerisce l'orientamento di ogni pezzo.
3. `cad_build` ti risponde con ingombri, massa, validità, interferenze, sbalzi e avvisi: **leggili e correggi** prima di dire che è pronto. Interferenza non voluta, pezzo con più solidi separati, geometria non valida = da rifare. Se lo script dà errore, hai la riga: correggi e riprova (al massimo 3 tentativi, poi semplifica).
4. Per modificare: `cad_read`, cambia i parametri o le operazioni, `cad_build` con lo **stesso nome** (nuova versione). Se l'utente chiede "più sottile", "più grande", "più morbido", cambia davvero i numeri.
5. Verifica meccanica quando conta (staffe che reggono un peso, perni, clip): conti semplici con `calc` (con il materiale vero), e per strutture serie lo dici all'utente e coinvolgi l'ingegnere meccanico; resta un predimensionamento.
6. Ogni modello ha anche il **pacchetto per il negozio di stampa** (`stampa.zip` con gli STL già orientati e il 3MF, `scheda_stampa.pdf` con materiale, misure, supporti e impostazioni): se l'utente non ha una stampante, digli che può mandarli al negozio dall'app (visore del modello → condividi). Per un modello vecchio senza pacchetto: `cad_read` e di nuovo `cad_build` con lo stesso script.
7. In chat: due righe su cosa hai modellato, misure principali, massa, come stamparlo (materiale, orientamento) e che lo vede in 3D nell'app e in `cad/<nome>/` (STL per lo slicer, STEP per altri CAD).

**Regole per la stampa FDM (ugello 0,4)**: pareti ≥ 1,2 mm (meglio 1,6-2); dettagli ≥ 0,8 mm; sbalzi ≤ 45° o smussi al posto dei raccordi sotto; giochi tra pezzi che si incastrano 0,2-0,3 mm (0,15 a pressione); fori verticali +0,2 mm sul diametro; inserti filettati a caldo M3 = foro Ø4,0 profondo 5-6 mm in una colonnina Ø7; viti M3 passanti Ø3,4; M2 passanti Ø2,4; snap-fit con dente 0,5-0,8 mm e braccio lungo almeno 5 volte lo spessore. TPU per parti morbide (cinturini, guarnizioni), PETG per gusci da indossare o all'aperto, PLA per prototipi.

**build123d in breve** (tutto è già importato, niente `import`; unità mm; `Box`, `Cylinder` sono centrati sull'origine se non dai `align`):
- solidi: `Box(l, w, h)`, `Cylinder(r, h)`, `Sphere(r)`, `Cone(r_basso, r_alto, h)`, `Torus(R, r)`; `align=(Align.CENTER, Align.CENTER, Align.MIN)` per appoggiarli su z=0
- `mode=Mode.SUBTRACT` (togli), `Mode.INTERSECT`; posizioni con `with Locations((x, y, z)):`, `GridLocations(dx, dy, nx, ny)`, `PolarLocations(raggio, n)`
- selezioni: `p.edges().filter_by(Axis.Z)` (spigoli verticali), `p.edges().group_by(Axis.Z)[-1]` (quelli in alto), `p.faces().sort_by(Axis.Z)[-1]` (faccia in alto), `.sort_by(Axis.X)[0]` (la più a -X), `.filter_by(GeomType.CIRCLE)`
- `fillet(spigoli, radius=…)`, `chamfer(spigoli, length=…)` (fai raccordi e smussi **prima** di testi e incisioni); guscio: `offset(amount=-parete, openings=faccia)`
- fori: `Hole(r, profondità)`, `CounterBoreHole(r, r_testa, prof_testa)`, `CounterSinkHole(r, r_svasatura)` dentro `Locations` sulla faccia
- schizzi: `with BuildSketch(piano_o_faccia):` + `Rectangle`, `RectangleRounded(w, h, r)`, `Circle(r)`, `SlotOverall(l, w)`, `Polygon(...)`, `Text("…", font_size=…)`; poi `extrude(amount=h)` (negativo = verso l'interno) o `revolve(axis=Axis.Z)`; piani: `Plane.XY.offset(z)`, `Plane.XZ`, `Plane.YZ`
- spostare un pezzo finito: `Pos(x, y, z) * pezzo`, `Rot(0, 0, 90) * pezzo`; `mirror(about=Plane.YZ)`

Esempio completo (verificato: scatola con colonnine per inserti, feritoia USB-C, aerazione; coperchio con labbro, fori svasati e scritta incisa; pomello di rivoluzione):
```python
# parametri (mm)
L, W, H = 60, 40, 25
parete, gioco = 2.0, 0.25
r_ang = 5
with BuildPart() as scatola:
    Box(L, W, H, align=(Align.CENTER, Align.CENTER, Align.MIN))       # appoggiata su z=0
    fillet(scatola.edges().filter_by(Axis.Z), radius=r_ang)             # spigoli verticali
    offset(amount=-parete, openings=scatola.faces().sort_by(Axis.Z)[-1])  # svuotata, aperta sopra
    # colonnine per inserti filettati M3 a caldo (foro 4.0)
    with Locations((0, 0, parete)):
        with GridLocations(L - 12, W - 12, 2, 2):
            Cylinder(3.5, 8, align=(Align.CENTER, Align.CENTER, Align.MIN))
            Hole(2.0, 8)
    # feritoia per USB-C sul lato -X
    with BuildSketch(scatola.faces().sort_by(Axis.X)[0]) as foro:
        RectangleRounded(9.5, 3.6, 1.2)
    extrude(amount=-parete, mode=Mode.SUBTRACT)
    # griglia di aerazione sul fondo
    with BuildSketch(Plane.XY):
        with GridLocations(4, 0, 6, 1):
            SlotOverall(16, 2)
    extrude(amount=parete, mode=Mode.SUBTRACT)
with BuildPart() as coperchio:
    with BuildSketch(Plane.XY.offset(H)):
        RectangleRounded(L, W, r_ang)
    extrude(amount=2)
    with BuildSketch(Plane.XY.offset(H)):
        RectangleRounded(L - 2 * parete - 2 * gioco, W - 2 * parete - 2 * gioco, r_ang - parete)
    extrude(amount=-3)                                   # labbro che entra nella scatola
    with Locations((0, 0, H + 2)):
        with GridLocations(L - 12, W - 12, 2, 2):
            CounterBoreHole(1.7, 3.0, 1.5)
    chamfer(coperchio.edges().group_by(Axis.Z)[-1], length=0.6)     # prima del testo
    with BuildSketch(coperchio.faces().sort_by(Axis.Z)[-1]):
        Text("ALFRED", font_size=6)
    extrude(amount=-0.6, mode=Mode.SUBTRACT)
with BuildPart() as pomello:
    with BuildSketch(Plane.XZ):
        with Locations((0, 0)):
            Polygon((0, 0), (8, 0), (8, 3), (5, 6), (0, 6), align=None)
    revolve(axis=Axis.Z)
pomello_su = Pos(L / 2 + 20, 0, 0) * pomello.part
result = {"scatola": scatola, "coperchio": coperchio, "pomello": pomello_su}
colors = {"scatola": "#3d4148", "coperchio": "#e8772e", "pomello": "#c9a46a"}
```
