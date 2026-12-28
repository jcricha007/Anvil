"""Experimental three-point bending and a separate uniform platen test."""
import argparse
import json
from pathlib import Path
import numpy as np

from .composite_laminates import PlyMaterial, ply_stiffness, strain_transform


def _bending_rigidity(study, width, core):
    d = np.zeros((3,3))
    bottom, top = study['bottom_skin'], study['top_skin']
    def length(skin):
        return skin['ply_thickness_mm']*.001*len(skin['angles_deg'])
    z = -(length(bottom)+length(top)+core)/2
    for skin in (bottom,top):
        material = PlyMaterial(name=skin['name'], source=skin['source'], e1_pa=skin['e1_mpa']*1e6,
            e2_pa=skin['e2_mpa']*1e6, g12_pa=skin['g12_mpa']*1e6, nu12=skin['nu12'])
        q = ply_stiffness(material)
        for angle in skin['angles_deg']:
            end = z + skin['ply_thickness_mm']*.001
            t = strain_transform(angle)
            d += (t.T @ q @ t)*((end**3-z**3)/3)
            z = end
        z += core
    return width/np.linalg.inv(d)[0,0]


def _midspan(local, n, force):
    stride = len(local)//2
    k = np.zeros(((n+1)*stride,)*2)
    for i in range(n):
        sl = slice(i*stride,(i+2)*stride)
        k[sl,sl] += local
    u = np.zeros(len(k))
    rhs = np.zeros_like(u)
    center = n//2*stride
    rhs[center] = force
    fixed = [0,n*stride]
    free = np.delete(np.arange(len(k)),fixed)
    u[free] = np.linalg.solve(k[np.ix_(free,free)],rhs[free])
    residual = k @ u - rhs
    reactions = residual[fixed]
    if (not np.isfinite(u).all() or u[center] <= 0 or
            max(abs(residual[free]).max(),abs(reactions+force/2).max()) > 1e-7*force):
        raise ValueError('Strip equilibrium check failed.')
    return float(u[center])*1000, reactions.tolist()


def validate(raw, card, span_mm, force_n, compression_pa, interface):
    from oxcart_coreweave.sandwich import review
    from oxcart_coreweave.strip_benchmark import benchmark
    from oxcart_coreweave.strip_fe import check
    if interface != 'perfect':
        raise ValueError('Explicit perfect bonding is required.')
    report = review(raw,card)
    baseline = benchmark(raw,card,span_mm,force_n,64)
    study = json.loads(raw)
    placement = study['core']
    thickness = placement['thickness_mm']*.001
    width = study['width_mm']*.001
    properties = report['core']['effective_properties_mpa']
    modulus = properties.get('compression_modulus_t_mpa')
    if (not modulus or type(compression_pa) not in (float,int)
            or not 0 < compression_pa <= .01*modulus*1e6):
        raise ValueError('Require compression modulus and a positive pressure within 1% strain.')
    angle = np.deg2rad(placement['ribbon_angle_deg'])
    g = (properties['shear_modulus_lt_mpa']*np.cos(angle)**2
         + properties['shear_modulus_wt_mpa']*np.sin(angle)**2)*1e6
    ei = _bending_rigidity(study,width,thickness)
    ga = g*width*thickness
    n = 16
    h = span_mm*.001/n
    k_b = ei/h**3*np.array([[12,6*h,-12,6*h],[6*h,4*h*h,-6*h,2*h*h],
                             [-12,-6*h,12,-6*h],[6*h,2*h*h,-6*h,4*h*h]])
    k_s = ga/h*np.array([[1,-1],[-1,1]])
    bending, reactions = _midspan(k_b,n,force_n)
    shear, shear_reactions = _midspan(k_s,n,force_n)
    reference = baseline['closed_form_mm']
    refined = check(raw,card,span_mm,force_n,16)['runs']
    errors = [abs(r['midspan_mm']/(bending+shear)-1) for r in refined]
    if (abs(bending/reference['bending']-1) > 1e-7 or abs(shear/reference['shear']-1) > 1e-7
            or not errors[0] > errors[1] > errors[2] or errors[2] >= .0003):
        raise ValueError('Independent sandwich displacement or refinement check failed.')
    shortening = compression_pa*thickness/(modulus*1e6)
    top_shear = -shear_reactions[0]/(width*thickness)
    bottom_shear = reactions[0]/(width*thickness)
    bottom_pressure = shortening*report['core']['uniform_core_compression_stiffness_pa_per_m']
    return dict(scope='Experimental flat strip and separate compression test', interface=interface,
        study_sha256=report['study_sha256'], core=report['core'], layers=report['layers_bottom_to_top'],
        span_mm=span_mm, force_n=force_n, support_reactions_n=reactions,
        displacement_mm=dict(bending=bending,shear=shear,total=bending+shear),
        reference_mm=reference, refined=refined, refinement_relative=errors,
        core_shortening_mm=1000*shortening, left_half_shear_pa=[top_shear,bottom_shear],
        platen_normal_pa=[-compression_pa,bottom_pressure])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('coupon',type=Path)
    parser.add_argument('card',type=Path)
    for key in ('span-mm','force-n','compression-pa'):
        parser.add_argument('--'+key,type=float,required=True)
    parser.add_argument('--interface',choices=['perfect'],required=True)
    args = parser.parse_args()
    from oxcart_coreweave.core_card import MAX_CARD_BYTES
    from oxcart_coreweave.sandwich import MAX_STUDY_BYTES
    with args.coupon.open('rb') as study, args.card.open('rb') as card:
        out = validate(study.read(MAX_STUDY_BYTES+1),card.read(MAX_CARD_BYTES+1),
                       args.span_mm,args.force_n,args.compression_pa,args.interface)
    print(json.dumps(out,indent=2,allow_nan=False))


if __name__ == '__main__':
    main()
