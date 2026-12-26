# Refinement plan: roads, buildings and street details in the right place

Goal: every road and building in its true position and size, with real street details, using open data only.

Status: proposal, 26 December 2026. Nothing below is built yet. The current model (10 x 12.5 km, 265,729 buildings) was measured first, so each step fixes something that was found.

## What is wrong today

**Position.** Roads and buildings fit each other (0.4 m), but together they sit about 4 m too far south-east. In the worst tenth of the blocks it is about 9 m. Three other open maps agree on this to within 1 to 2 m: Google Open Buildings outlines, the 2023 satellite building map, and the Meta/WRI tree map.

| Within 500 m of | Out of place by | Buildings a road runs into | Missing buildings | Buildings no longer seen | Buildings with counted floors |
|---|---|---|---|---|---|
| Malibagh | 6 m | 406 (21%) | 67 | 40 | 11% |
| BRAC University | 4 m | 444 (17%) | 63 | 79 | 1% |
| Rampura | 4 m | 383 (22%) | 46 | 82 | 15% |
| Motijheel | 3 m | 211 (19%) | 69 | 38 | 2% |
| Khilgaon | 2 m | 450 (20%) | 46 | 59 | 1% |
| Mugda | 1 m | 222 (13%) | 61 | 19 | 0% |
| **Whole area** | **4 m** | **44,596 (17%)** | **7,735** | **8,428** | **10%** |

*Missing*: seen in both Google's outlines and the 2023 satellite map, but not in our model. *No longer seen*: in our model, but in neither of those. Of the 8,428, 2,113 were mapped in 2024 or later, so they may be new rather than gone. Both counts cover buildings of 30 m² and more.

**Road width.** Only 1,331 of 24,046 road pieces have a mapped width. The rest use one standard width per road type, which is too wide for small lanes: mapped residential streets are typically 3.6 m, drawn 5 m; mapped narrow lanes are 1.2 m, drawn 4 m.

**Height.** Buildings without counted floors use a satellite estimate that is off by 4.3 m on average, a little more than one storey. Moving buildings into place lowers that only to 4.1 m, so better heights need counted storeys.

**Trees** are placed at random wherever a 10 m satellite picture is green.

**Street objects.** 7,653 are mapped in this area and not drawn: 3,015 manhole covers, 624 lamps, 358 gates, 294 bus stops, 147 crossings, 73 traffic signals and others. They are unevenly spread: each of your five areas holds only 36 to 53 of them.

![One Malibagh block today and after a trial of steps 1 and 2](images/plan-malibagh.png)

The right side is a quick trial on real data, not a drawing: in this block, roads run into 57 of 193 buildings today and into none after the fix.

## Can Google Maps or Street View be used?

No. [Google's terms](https://cloud.google.com/maps-platform/terms) (section 3.2.3) say a customer "will not create content based on Google Maps Content". They name tracing roads and building outlines, and making 3D building models from its images, as examples. They also forbid bulk download of Street View images. The free tier has the same terms, and your own project rules exclude it too.

Google's *Open Buildings* data is different: it is published for reuse under CC BY 4.0. We already use its heights, and this plan adds its outlines.

## Sources

| Source | What it adds | Licence | State |
|---|---|---|---|
| Google Open Buildings v3 | 283,372 outlines in this area, to check positions and find missing buildings | CC BY 4.0 | Tested |
| Open Buildings 2.5D Temporal | Heights, and which buildings stood in 2023 | CC BY 4.0 | In use |
| Meta/WRI canopy height v2 | Real tree positions and heights at about 1 m | CC BY 4.0 | Tested |
| OpenStreetMap, via Overture | Street objects, 4,675 single trees, crossings, mapped widths | ODbL | Downloaded, partly used |
| Overture places | 80,565 named shops, offices, schools and hospitals for signs and labels (22,187 with good confidence) | CDLA-Permissive 2.0, a few Apache 2.0 or CC0 | Tested |
| Copernicus DEM, 30 m | Gentle ground slopes | Free, with credit | Reachable |
| Mapillary street photos | Storeys, wall colours, signs, and detected poles, lamps and benches with coordinates | CC BY-SA | Needs network permission and a free access token |
| Wikimedia Commons | Landmark photos | Differs per photo | Needs network permission |
| OpenAerialMap | Aerial and drone pictures, if any cover Dhaka | Mostly CC BY 4.0, to confirm per picture | Needs network permission |

Rejected: Google Maps, Street View and 3D Tiles (terms); GlobalBuildingAtlas heights and models (non-commercial); Maxar Open Data (non-commercial); the Dhaka shapefile on GitHub (no licence).

## Three ways to do it

| | Fixes | You provide |
|---|---|---|
| A. Open maps only | Steps 1 to 5 | Nothing |
| **B. Open maps and open street photos (recommended)** | Steps 1 to 7 | Permission to reach the photo sites, and a free Mapillary token |
| C. Your own survey | The finest detail, at a few chosen sites | Phone videos or drone photos you took |

B is recommended because open maps hold almost no street objects and few counted floors in your five areas, so only photos can fill that gap. Steps 1 to 5 are the same in A and B, so work can start before the token arrives. C can be added later for single landmarks.

## Steps

The pilot is one square kilometre of Malibagh, where the error is largest. You see before and after pictures and the same measurements as above. If you approve, the other areas follow.

1. **Put everything in place.** Measure the shift per 500 m block against the three maps, smooth it between blocks, and move roads, buildings, water, railways, flyovers, landmarks and cameras together. Buildings that came from Google's outlines are already right and stay.
   *Done when* 9 of 10 blocks are within 2 m of all three maps.
2. **Real road shapes.** Take the width from the map where it exists, otherwise from the space between facing buildings. Add proper junction corners, dividers, kerbs and footpaths. Where a road line passes through a building (6,488 buildings), move it into the gap beside it or cut a passage. No cars in lanes too narrow for them.
   *Done when* no road runs into a building, and every width that is still a guess is marked as one.
3. **Correct the buildings.** Add the missing ones and check the doubtful ones. Measure heights again after the move.
   *Done when* each of the 7,735 and 8,428 cases is added, kept or removed by a written rule.
4. **Real trees and ground.** Put trees where the tree map shows them, at their real height, with trunks outside buildings. Add gentle slopes.
   *Done when* tree cover per 100 m block is within 10 percentage points of the tree map.
5. **Street details already mapped.** Draw lamps, crossings, signals, bus stops, gates and power towers at their mapped positions, and put real names on shops and offices.
   *Done when* every mapped object is in the model.
6. **Street photos.** Count storeys, read wall colours and signs, and place poles, lamps and signs from photos. Only measurements and facts are taken, no photo is copied into the model. Where no open photo exists, your own walking or driving video can fill the gap.
   *Done when* storeys are counted on 80% of the buildings the photos show, and 50 of them pass a check by eye.
7. **More landmarks.** Candidates found in the data: City Centre, Bangladesh Bank, Sena Kalyan Bhaban and Janata Bank Bhaban (Motijheel), Mugda Medical College, Mouchak Market (Malibagh), BTV Bhaban (Rampura), and the flyovers.
8. **New files.** The same eight views in 4K beside the old ones, a new `.blend`, and updated credits.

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

- Open maps can bring this to about 2 m of the true position. Centimetre accuracy needs surveyed points or a drone survey with ground markers.
- The three maps could share a small common error. About 20 GPS points on road corners would settle that. They can come from photo tracks or from your phone.
- Buildings finished after 2023 are not in the satellite map, so they depend on OpenStreetMap or photos.
- Courtyards and lanes that nobody has photographed keep invented facades.

## How it was measured

Per 500 m block, our building outlines were slid over each comparison map until they fitted best (344 blocks for the outlines, 308 for the satellite map, six areas for the trees). The direction was tested with a shape moved by a known distance. Height errors use buildings with counted floors that were kept out of the estimate, in separate 1 km blocks. A road "runs into" a building when they overlap by more than 2 m².
