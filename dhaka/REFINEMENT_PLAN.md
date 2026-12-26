# Refinement plan: roads, buildings and street details in the right place

Goal: every road and building in its true position and size, with real street details, using open data only.

Status, 26 December 2026: a first round is built for all of eastern Dhaka (10 x 12.5 km), see *Results*. Counted storeys, real wall colours, kerbs, signs and landmarks are still to do. The original model (265,729 buildings) was measured first, so each step fixes something that was found.

The first version of this plan said everything should move 4 m north-west. That came from satellite maps, which turned out to lie 1 to 2 m too far west themselves. This version uses recorded GPS tracks instead.

## What is wrong today

**Position.** Roads and buildings fit each other (0.4 m), but together they need to move about 3.5 m north and 1 m west. This comes from 1,122 km of public GPS tracks, recorded here on 88 days. A satellite picture gives nearly the same answer: 4.1 m north and 0.4 m west.

| Area | Out of place by | Buildings a road runs into | Missing buildings | Buildings no longer seen | Buildings with counted floors | Covered by open drone photos |
|---|---|---|---|---|---|---|
| Rampura | 5 m | 383 (22%) | 46 | 82 | 15% | 100% |
| Malibagh | 3 m | 406 (21%) | 67 | 40 | 11% | none |
| Khilgaon | 4 m | 450 (20%) | 46 | 59 | 1% | none |
| Mugda | 6 m | 222 (13%) | 61 | 19 | 0% | none |
| Motijheel | 5 m | 211 (19%) | 69 | 38 | 2% | none |
| BRAC University | 5 m | 444 (17%) | 63 | 79 | 1% | 52% |
| **Whole model** | **4 m** | **44,596 (17%)** | **7,735** | **8,428** | **10%** | **39%** |

Each area is a circle of 500 m radius, except for the position, which needs more tracks and uses 1.5 km. *Missing*: seen in both Google's outlines and the 2023 satellite map, but not in our model. *No longer seen*: in our model, but in neither of those. Of the 8,428, 2,113 were mapped in 2024 or later, so they may be new rather than gone. Both counts cover buildings of 30 m² and more.

**Road width.** Only 1,331 of 24,046 road pieces have a mapped width. The rest use one standard width per road type, which is too wide for small lanes: mapped residential streets are typically 3.6 m, drawn 5 m; mapped narrow lanes are 1.2 m, drawn 4 m.

**Flyovers and metro.** Flyovers cut through 692 buildings and the metro track through 22, including a tower at Shapla Chattar.

**Height.** Buildings without counted floors use a satellite estimate that is off by 4.3 m on average, a little more than one storey. Moving buildings into place lowers that only to 4.1 m, so better heights need counted storeys.

**Trees and roofs.** Trees are placed at random wherever a 10 m satellite picture is green. Almost all roofs are invented. In the block below, several small tin-roofed houses are missing too.

![The same Rampura block on a drone photo and in our model](images/plan-roofs.jpg)

**Street objects.** 7,653 are mapped in this area and not drawn: 3,015 manhole covers, 624 lamps, 358 gates, 294 bus stops, 147 crossings, 73 traffic signals and others. They are unevenly spread: each of your five areas holds only 36 to 53 of them.

![One Rampura block on a real drone photo: our roads today and after a trial](images/plan-roads.jpg)

Left and right show the same block, one of the worst in Rampura, on a real drone photo. The map was slid 1.2 m to line up with this photo. The right side is a quick trial of step 2 on real data, not a drawing. Across your five areas and BRAC University, the trial cut the buildings hit by a road from about 2,100 to 165. It used only our own map, so the photo is an independent check: the roads now follow the real lanes.

## Can Google Maps or Street View be used?

No. [Google's terms](https://cloud.google.com/maps-platform/terms) (section 3.2.3) say a customer "will not create content based on Google Maps Content". They name tracing roads and building outlines, and making 3D building models from its images, as examples. They also forbid bulk download of Street View images. The free tier has the same terms, and your own project rules exclude it too.

Google's *Open Buildings* data is different: it is published for reuse under CC BY 4.0. We already use its heights, and this plan adds its outlines.

## What to use instead

The best find is on OpenAerialMap: 85 open drone mosaics of this area, all by Geo-Planning for Advanced Development (GPAD), most of them from 2023. At 5 cm per pixel or finer, they show roof gardens, water tanks, kerbs and single trees. They cover all of Rampura and half of the area around BRAC University, but none of the other four areas.

| Source | What it adds | Licence | State |
|---|---|---|---|
| OpenAerialMap drone photos | Real roofs, trees, lanes, kerbs and ground colours | CC BY 4.0 | Tested |
| OpenStreetMap public GPS tracks | The true position of the roads | Not stated clearly for tracks, so only the measured shift is used | Tested |
| Google Open Buildings v3 | 283,372 outlines, to find missing and vanished buildings | CC BY 4.0 | Tested |
| Open Buildings 2.5D Temporal | Heights, and which buildings stood in 2023 | CC BY 4.0 | In use |
| Meta/WRI canopy height v2 | Tree positions and heights at about 1 m, where there is no drone photo | CC BY 4.0 | Tested, not good enough here |
| OpenStreetMap, via Overture | Street objects, 4,675 single trees, crossings, mapped widths | ODbL | Downloaded, partly used |
| Overture places | 80,565 named shops, offices, schools and hospitals for signs (22,187 with good confidence) | CDLA-Permissive 2.0, a few Apache 2.0 or CC0 | Tested |
| Copernicus DEM, 30 m | Gentle ground slopes | Free, with credit | Reachable |
| Mapillary street photos | Storeys, wall colours, signs, and detected poles, lamps and benches with coordinates | CC BY-SA 4.0 unless marked otherwise | Counted, see below |
| Wikimedia Commons | Landmark photos: at least 200 with a location around Kamalapur station | Differs per photo, mostly CC BY-SA 4.0 | Reachable |

Street photos and detected objects within 500 m of each centre:

| Area | Photos | Since 2020 | Roads with a photo within 15 m | Detected objects | Poles and street lights among them |
|---|---|---|---|---|---|
| Rampura | 2,874 | 1,403 | 60% | 1,589 | 554 |
| Malibagh | 4,236 | 290 | 65% | 1,369 | 562 |
| Khilgaon | 3,078 | 378 | 55% | 493 | 242 |
| Mugda | 690 | 12 | 45% | 244 | 125 |
| Motijheel | 2,813 | 1,091 | 57% | 1,463 | 601 |
| BRAC University | 1,018 | 428 | 27% | 750 | 222 |

Most other detected objects are shop signs, advertisements and banners. Many photos are from 2015 to 2019, above all in Malibagh, Khilgaon and Mugda, so newer buildings can be missing there. Almost none are 360° photos.

Two of these licences are open but not on the list in your project rules (ODbL, CC BY 4.0, Copernicus, CC0): CC BY-SA for street photos and CDLA-Permissive for place names. Street photos are included because you provided the token for them. Place names are used only if you agree.

Rejected: Google Maps, Street View and 3D Tiles (terms); GlobalBuildingAtlas, Maxar Open Data and a 2019 Maxar mosaic of Dhaka (non-commercial); the Dhaka shapefile on GitHub (no licence); KartaView street photos (its server has no valid security certificate).

## Results: all of eastern Dhaka

![Malibagh, Khilgaon, Mugda and Motijheel before and after](images/areas-before-after.jpg)

| Buildings that a road runs into | Before | After |
|---|---|---|
| Rampura | 388 | 31 |
| Malibagh | 415 | 27 |
| Khilgaon | 452 | 53 |
| Mugda | 223 | 29 |
| Motijheel | 214 | 26 |
| BRAC University | 446 | 42 |
| **Whole model** | **45,382 (17%)** | **5,118 (2%)** |

Areas are circles of 500 m radius, and only roads at ground level are counted.

What changed outside the photographed square:

- **Roads:** every road slides into the gap between the buildings and takes the width of that gap. No cars where they do not fit.
- **Buildings:** 7,789 missing ones added and 4,655 vanished ones removed, each only when two sources agree, and none added on railway tracks or landmark sites. Tried on the photographed square and judged by eye, about 20 of 24 additions and 20 of 24 removals were right, so expect roughly one in six to be wrong.
- **Flyovers, metro and rail bridges:** nothing sticks through them any more. 1,056 buildings were trimmed at the edge, 56 lowered to fit below and 111 removed. Where the map puts a deck through a building, one of the two is misplaced, and this does not tell which.
- **Trees:** 894,292, placed from the 2025 satellite greenness, with settings tuned on the drone photo. Tried on the photographed square, this rule puts tree cover within 10 percentage points of the photo in 94% of the 100 m blocks, up from 57% with the old rule. The settings were tuned on that same square, so expect somewhat less elsewhere. On open fields only a few trees are kept, which could not be checked. Railway land and sports grounds stay clear. Inside the square itself the model uses single trees found in the photo instead. Those are too few: they cover 5% of the ground, against 14% in the photo, and 73% of the blocks match. The rest shows only as green ground.
- **Poles and street lights:** 25,477, detected in street photos and set at the nearest road edge. They stand only where someone took photos.

Not checked: outside the photographed square, buildings keep their mapped position, and no open photo exists to test the fitted roads against. The common shift of about 3.5 m north and 1 m west (step 1) is not applied, because it moves everything together and shows in no picture.

The Meta tree height map was dropped: in the same square it found only about a tenth of the greenery, and many of its trees were roofs.

## Pilot result: one square kilometre of Rampura

![The same camera before and after the pilot](images/pilot-before-after.jpg)

| In the square | Before | After |
|---|---|---|
| Buildings that roads run into | 522 of 2,629 | 39 of 2,736 |
| Buildings lined up with the drone photo one neighbourhood at a time | none | all (half moved 2 m or more, one in ten more than 5.7 m) |
| Buildings added / removed | | 185 / 78 |
| Roofs and ground | invented | from the drone photo |
| Trees | random | 1,814 located in the photo |
| Poles and street lights | none | 411, detected in street photos and set at the nearest road edge |

These counts are not a check against surveyed ground. Outlines, roads and trees are fitted to the same photo, so the photo's own error of 1 to 4 m stays.

Not solved yet:

- Stair houses and tanks on roofs are flat, because they are only in the photo.
- Wall colours and most heights are still estimated. Measuring heights automatically from the calibrated street photos was tried and dropped: on 13 buildings with counted floors it was about 5 m off on average, no better than the satellite heights. Storeys have to be counted by eye or from other photos.
- Tree heights are estimated from the crown width.
- Kerbs, dividers and mapped street objects from steps 2 and 5 are not added.

## Three ways to do it

| | What you get | You provide |
|---|---|---|
| A. Open maps only | Right positions, roads between the buildings, missing buildings, mapped street objects | Nothing |
| **B. Open maps, drone photos and street photos (recommended)** | A, plus real roofs, trees and ground where drone photos exist, and storeys, walls, signs and poles where street photos exist | A free Mapillary token (provided) |
| C. Your own photos | The finest detail at places you choose, and real roofs in the four areas without drone photos | Phone videos of streets, or drone photos where flying is allowed |

B is recommended because only photos show real roofs, walls and street objects. C can be added later, one place at a time.

## Steps

The pilot is one square kilometre of Rampura, because the drone photos cover all of it and every result can be checked against them. You see before and after pictures and the same measurements as above. The other areas followed.

1. **Put everything in place.** Move all layers together by the measured amount. The 12% of buildings that came from satellite outlines need a different move and get their own. Where the tracks or a photo still show more than 2 m, that neighbourhood is corrected separately. You will not see this step in a picture, because everything moves together, but only then do photos and other maps land on the right building.
   *Done when* the roads are within 1 m of the GPS tracks over the whole model, and within 2 m in each of your five areas.
2. **Real road shapes.** Slide each road into the gap between the buildings and give it the width of that gap, as in the trial. Check what is left on the photos: a passage under a building, or a mistake in the map. Do the same for flyovers and the metro. Add junction corners, kerbs, footpaths and dividers. No cars in lanes too narrow for them.
   *Done when* no road, flyover or metro track runs into a building except at a marked passage.
3. **Correct the buildings.** Add the missing ones and check the doubtful ones, on the drone photo where there is one. Give each photographed roof its real type (concrete, tin or garden), with its stair house and tanks. Measure heights again after the move.
   *Done when* each of the 7,735 and 8,428 cases is added, kept or removed by a written rule, and 100 roofs pass a check by eye.
4. **Real trees and ground.** Put trees where the drone photo or the tree map shows them, at their real height, with trunks outside buildings. Take roof and ground colours from the drone photos. Add gentle slopes.
   *Done when* tree cover per 100 m block is within 10 percentage points of the photo or tree map.
5. **Street details already mapped.** Draw lamps, crossings, signals, bus stops, gates and power towers at their mapped positions, and put real names on shops and offices.
   *Done when* every mapped object is in the model.
6. **Street photos.** Count storeys, read wall colours and signs, and place poles, lamps and signs from them. Only measurements and facts are taken; no street photo is copied into the model. Where no open photo exists, your own walking or driving video can fill the gap.
   *Done when* storeys are counted on 80% of the buildings the photos show, and 50 of them pass a check by eye.
7. **More landmarks.** Candidates found in the data: City Centre, Bangladesh Bank, Sena Kalyan Bhaban and Janata Bank Bhaban (Motijheel), Mugda Medical College, Mouchak Market (Malibagh), BTV Bhaban (Rampura), and the flyovers.
8. **New files.** The same eight views in 4K in place of the old ones, a new `.blend`, and updated credits.

## What else is possible

Quick, with the same data:
- Eye-level street views in each area
- Night, sunset and rainy-season versions of the same views
- A web map where a click on a building shows its name, height and source

Larger:
- A fly-through film. At about 3 minutes per picture, 10 seconds would take about 12 hours on this machine, so it needs a computer with a graphics card
- The whole city: 869,746 buildings are already prepared
- Moving traffic, and metro trains running to timetable
- Studies on the model: waterlogging, shade and heat, solar roofs, walking distance to metro stations
- Versions for games, VR and 3D printing
- A monthly refresh that also lists what changed in the city
- Sending corrections back to OpenStreetMap, where a person confirms each one

## Limits

- Open data can bring this to about 1 to 2 m of the true position. GPS tracks from different years ask for 2 to 5 m north, so the 3.5 m may be off by 1 m or more. Only points measured with survey equipment can settle that.
- The drone photos are 1 to 4 m out of place themselves, depending on the flight. Each one is lined up with the corrected map before use.
- Most of the drone photos are from 2023. Newer buildings depend on OpenStreetMap or street photos.
- Courtyards and lanes that nobody has photographed keep invented facades.

## How it was measured

- **Position:** 242,555 points from 257 public tracks (2008 to 2026). Our roads were slid until they fitted the tracks best. In a test, roads moved by a known amount gave that amount back. The satellite check slid our building outlines over a Sentinel-2 picture in the same way.
- **Outlines against drone photos:** 84 mosaics, in blocks of 250 m. A clear fit was found in a third of the 946 blocks. With the outlines put in the wrong place on purpose, that happened in 1 of 109. In the 28 mosaics with enough clear blocks, half of the blocks are within 0.7 m of the photo and 84% within 2 m, once each photo's own shift is taken out.
- **Roads and buildings:** a road "runs into" a building when they overlap by more than 2 m². For flyovers and the metro, only buildings taller than the deck count.
- **Heights:** the error comes from buildings with counted floors that were kept out of the estimate, in separate 1 km blocks.
