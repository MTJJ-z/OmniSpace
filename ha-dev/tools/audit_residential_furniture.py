"""Supplemental furniture QA. Expected bounds are annotated A5.4 rectangles and visual layout criteria."""
import csv
import json
import math
import argparse
import hashlib

from PIL import Image, ImageDraw, ImageFont
from audit_residential_pdf import sample_pdf, world_to_screen
from pathlib import Path

# PDF native crop coordinates: min x, min y, max x, max y.
# A rectangle denotes the footprint of the indicated symbol or the proposed cabinet insert.
# A heading describes the semantic detail (e.g. an open front or a bed head), not a node transform.
PLAN = {
    'kitchen-run': ('Quartz_countertop', (352,112,568,190), 'Oven_door', 'Ceramic_cooktop', 'south', 10, 'Cabinet-and-cooktop portion of the north worktop before the shaded clearance extension'),
    'kitchen-peninsula': ('Counter_rim|Counter_side', (290,356,490,463), 'Mixer_post', 'Pressed_stainless_sink', 'south', 14, 'Peninsula outline at the labelled 5 ft run and 2 ft 10 in depth'),
    'kitchen-fridge': ('.*', (492,351,588,446), 'Brushed_stainless_door', 'Refrigerator_housing', 'north', 10, 'Refrigerator solid outline beside peninsula'),
    'master-bed': ('Oak_platform', (1248,730,1498,917), 'Upholstered_headboard', 'Oak_platform', 'west', 8, '60 by 80 inch dashed label outline, head on left wall'),
    'master-wardrobe': ('Oak_wardrobe_case', (1550,383,1607,579), 'Panel_door', 'Oak_wardrobe_case', 'west', 14, 'Cabinet insert in D4 recess with opening to west'),
    'bed3-wardrobe': ('Oak_wardrobe_case', (808,648,908,723), 'Panel_door', 'Oak_wardrobe_case', 'south', 12, 'Cabinet insert in D4 recess, allow front track'),
    'bed2-wardrobe': ('Oak_wardrobe_case', (1106,558,1228,612), 'Panel_door', 'Oak_wardrobe_case', 'south', 13, 'Cabinet insert in D4 recess, allow front track'),
    'bath1-fixtures': ('Enamel_bathtub_shell', (603,174,697,361), 'Shower_head', 'Enamel_bathtub_shell', 'north-south with north shower', 7, 'First tub alcove edge, long axis north to south. Shower head location is assumed'),
    'bath2-fixtures': ('Enamel_bathtub_shell', (1259,174,1354,362), 'Shower_head', 'Enamel_bathtub_shell', 'north-south with north shower', 7, 'Second tub alcove edge, long axis north to south. Shower head location is assumed'),
    'bath1-toilet': ('Porcelain_bowl|Cistern|Cistern_lid', (728,112,782,205), 'Cistern|Cistern_lid', 'Porcelain_bowl', 'north', 9, 'Bowl and north-wall tank outline'),
    'bath2-toilet': ('Porcelain_bowl|Cistern|Cistern_lid', (1400,112,1455,205), 'Cistern|Cistern_lid', 'Porcelain_bowl', 'north', 9, 'Bowl and north-wall tank outline'),
    'bath1-vanity': ('Counter_rim|Counter_side', (809,112,923,187), 'Mixer_post', 'Glazed_vanity_basin', 'north', 7, 'Lavatory countertop outline and wall-side faucet'),
    'bath2-vanity': ('Counter_rim|Counter_side', (1498,112,1611,187), 'Mixer_post', 'Glazed_vanity_basin', 'north', 7, 'Lavatory countertop outline and wall-side faucet'),
}
# A5.4 leaves these furniture symbols blank. Expected envelopes are intentional design
# limits in the known room. The generated views determine the category and relative placement.
# Layout envelopes are therefore coarser than the survey of depicted building components.
VISUAL = {
    'living-sofa': ((440,735,590,1110), 'Backrest', 'Seat_cushion', 'east', 'public-zone.png / sofa at shared east wall'),
    'living-table': ((294,810,418,1022), 'Oval_oak_top', '', 'north-south', 'public-zone.png / oval centre table between furnishings'),
    'living-tv': ((129,768,222,1054), 'Television_glass', 'Television_bezel', 'east', 'public-zone.png / television opposite sofa'),
    'living-chair': ((280,1030,441,1202), 'Seat_cushion', 'Back_pad', 'north', 'public-zone.png / armchair near south window facing the tea table'),
    'living-rug': ((203,738,535,1158), 'Low-pile_woven_rug', '', 'north-south', 'public-zone.png / rug behind the seating footprints'),
    'bed3': ((604,928,866,1193), 'Upholstered_headboard', 'Oak_platform', 'west', 'bedrooms.png / single bed towards exterior, head towards side wall'),
    'bed2': ((980,845,1219,1189), 'Upholstered_headboard', 'Oak_platform', 'south', 'bedrooms.png / bed towards exterior, closet and swing kept clear'),
    'bed3-nightstand': ((600,1095,682,1205), 'Drawer_front', 'Oak_bedside_case', 'south', 'bedrooms.png / bedside light beside head end'),
    'bed2-nightstand': ((1145,1080,1233,1187), 'Drawer_front', 'Oak_bedside_case', 'south', 'bedrooms.png / bedside light beside head end'),
    'master-nightstand': ((1243,640,1318,746), 'Drawer_front', 'Oak_bedside_case', 'south', 'bedrooms.png / bedside light adjacent to A5.4 bed envelope'),
    'balcony-planter': ((1499,1130,1613,1231), 'Unglazed_planter', '', None, 'whole-home.png / planters away from D6 travel path'),
}


def px_to_xz(x,y):
    return [(x-135)*12.192/1501.5-6.096,(1212-y)*9.144/1125.5-4.572]


def raster_rect(bounds):
    min_x,max_z = px_to_xz(*bounds[:2])
    max_x,min_z = px_to_xz(*bounds[2:])
    return [min_x,min_z,max_x,max_z]


def find_bounds(pieces, expression):
    import re
    matches = [part['bounds'] for part in pieces if re.match(f'^(?:{expression})(?:[0-9]+)?$',part['name'])]
    assert matches, (expression,[piece['name'] for piece in pieces])
    return [min(p[0] for p in matches),min(p[1] for p in matches),max(p[2] for p in matches),max(p[3] for p in matches)]


def centre(bounds):
    return [(bounds[0]+bounds[2])/2,(bounds[1]+bounds[3])/2]


def orientation(pieces, front, centre_mark, direction):
    if direction is None:
        return None,None,None
    if direction in ('north-south', 'north-south with north shower'):
        bounds = find_bounds(pieces, centre_mark if centre_mark else front)
        x_span = bounds[2] - bounds[0]
        z_span = bounds[3] - bounds[1]
        axis = [0, 1] if z_span > x_span else [1, 0]
        north_shower = not centre_mark or centre(find_bounds(pieces, front))[1] > centre(bounds)[1]
        return axis, 0 if axis[1] else 90, bool(axis[1] and north_shower)
    here = centre(find_bounds(pieces,front))
    there = centre(find_bounds(pieces,centre_mark))
    delta = [b-a for a,b in zip(there,here)]
    vector = dict(east=[1,0],west=[-1,0],north=[0,1],south=[0,-1])[direction]
    if math.hypot(*delta) < .00025:
        return delta,None,False
    cosine = max(-1,min(1,sum(a*b for a,b in zip(delta,vector))/math.hypot(*delta)))
    angle = math.degrees(math.acos(cosine))
    return delta, angle, angle <= 20


def rounded(values):
    return [round(x,5) for x in values]


def draw_source_overlay(source, output, rows):
    crop, similarity = sample_pdf(source)
    canvas = Image.fromarray(crop).convert('RGB')
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.truetype('arial.ttf', 19)
    for index, row in enumerate(rows, start=1):
        box = row['expected_pdf_pixel_box']
        left, front, right, back = row['measured_xz_bounds_m']
        top_left = world_to_screen((left, back))
        bottom_right = world_to_screen((right, front))
        source_color = '#ac4317' if row['expected_source'].startswith('A5.4') else '#47743b'
        draw.rectangle(box, outline=source_color, width=2)
        draw.rectangle([top_left, bottom_right], outline='#0074b3', width=2)
        draw.text((box[0]+3,box[1]+1), str(index), font=font, fill=source_color,
                  stroke_width=2, stroke_fill='white')
    canvas.save(output/'furniture-pdf-overlay.png')
    return similarity


def main(source, runtime, output):
    measured = json.loads(runtime.read_text(encoding='utf8'))
    assert set(measured['parts']) == set(PLAN)|set(VISUAL)
    rows = []
    for key,part in measured['parts'].items():
        pieces = part['pieces']
        if key in PLAN:
            footprint, expected_px, marker, pivot, direction, tol_px, note = PLAN[key]
            expected_bound = raster_rect(expected_px)
            actual_bound = find_bounds(pieces,footprint)
            delta = [actual-value for value,actual in zip(expected_bound,actual_bound)]
            tol_m = tol_px*.00813
            metric = 'signed edge difference'
            basis = 'A5.4 PDF detail 1 symbol/alcove'
        else:
            expected_px, marker, pivot, direction, note = VISUAL[key]
            expected_bound = raster_rect(expected_px)
            actual_bound = part['bounds']
            delta = [max(0,expected_bound[0]-actual_bound[0]),max(0,expected_bound[1]-actual_bound[1]),
                     max(0,actual_bound[2]-expected_bound[2]),max(0,actual_bound[3]-expected_bound[3])]
            tol_m = .015
            footprint = 'all GLB vertices'
            metric = 'out-of-envelope distances'
            basis = 'approval layout envelope inside A5.4 geometry; visual reference determines usage'
        actual_vector,angle,pass_angle = orientation(pieces,marker,pivot,direction)
        matrix_delta = max(abs(a-b) for a,b in zip(part['matrix'],measured['inRoom'][part['room']][key]))
        expected_centre = centre(expected_bound) if key in PLAN else None
        actual_centre = centre(actual_bound)
        centre_error = math.dist(expected_centre, actual_centre) if expected_centre else None
        yaw = math.atan2(-part['matrix'][2], part['matrix'][0])
        row = dict(no=len(rows)+1, asset=key,room=part['room'],expected_source=basis,source_note=note,measured_mesh=footprint,
            expected_pdf_pixel_box=list(expected_px),expected_xz_bounds_m=rounded(expected_bound),
            measured_xz_bounds_m=rounded(actual_bound),edge_metric=metric,edge_delta_m=rounded(delta),
            expected_centre_xz_m=rounded(expected_centre) if expected_centre else None,
            measured_centre_xz_m=rounded(actual_centre),
            centre_delta_m=round(centre_error,5) if centre_error is not None else None,
            centre_tolerance_m=round(tol_m*math.sqrt(2),5) if expected_centre else None,
            centre_within_tolerance=centre_error<=tol_m*math.sqrt(2) if expected_centre else None,
            tolerance_m=round(tol_m,5),footprint_within_tolerance=max(abs(x) for x in delta)<=tol_m,
            expected_orientation=direction, measured_world_yaw_rad=round(yaw,6),
            orientation_tolerance_deg=20 if direction else None,orientation_measured_from=([marker,pivot] if direction else None),
            measured_orientation_xz=(rounded(actual_vector) if actual_vector else None),
            angle_delta_deg=(round(angle,3) if angle is not None else None),orientation_within_tolerance=pass_angle,
            room_switch_max_matrix_delta=matrix_delta)
        rows.append(row)
    summary = dict(assets=len(rows), footprint_pass=sum(r['footprint_within_tolerance'] for r in rows),
                   orientation_applicable=sum(r['expected_orientation'] is not None for r in rows),
                   orientation_pass=sum(r['orientation_within_tolerance'] is True for r in rows),
                   plan_centres_within_tolerance=sum(r['centre_within_tolerance'] is True for r in rows),
                   plan_centres_applicable=len(PLAN),
                   max_matrix_delta=max(r['room_switch_max_matrix_delta'] for r in rows))
    output.mkdir(exist_ok=True)
    similarity = draw_source_overlay(source, output, rows)
    info=dict(build=measured['build'],asset_sha256=measured['glbSHA256'],
              source_sheet='A5.4, PDF page 1, detail 1',
              source_sha256=hashlib.sha256((source/'source-original.pdf').read_bytes()).hexdigest(),
              crop_correlation=round(similarity,6),
              coordinate_order='minX,minZ,maxX,maxZ; metres',summary=summary, rows=rows)
    (output/'furniture-boundary-orientation.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    reports = {
        'furniture-boundary-orientation.csv': rows,
        'furniture-plan.csv': [row for row in rows if row['asset'] in PLAN],
        'furniture-visual-only.csv': [row for row in rows if row['asset'] in VISUAL],
    }
    for name, report_rows in reports.items():
        with (output/name).open('w',encoding='utf-8-sig',newline='') as handle:
            csv_writer = csv.DictWriter(handle,fieldnames=list(rows[0]))
            csv_writer.writeheader()
            csv_writer.writerows(report_rows)
    print(summary)
    for row in rows:
        if not row['footprint_within_tolerance'] or row['orientation_within_tolerance'] is False:
            print(row['asset'],row['edge_delta_m'],row['tolerance_m'],row['expected_orientation'],row['angle_delta_deg'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    parser.add_argument('runtime',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    main(args.source, args.runtime, args.output)
