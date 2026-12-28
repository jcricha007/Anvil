"""Small-displacement rectangular Kirchhoff–Love laminate elements (SI)."""
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt
from .models import Record
from .layered_composite_models import frame, Vector
from .composite_laminates import laminate_stiffness
from .coreweave_screen import section_request
from .coreweave_field import regions


class Panel(Record):
    version: Literal['coreweave-flat-1']
    zones: list[str] = Field(min_length=1,max_length=32)
    origin_m: Vector
    axis_x: Vector
    axis_y: Vector
    length_m: FiniteFloat = Field(gt=0,le=100)
    width_m: FiniteFloat = Field(gt=0,le=100)
    nx: StrictInt = Field(ge=1,le=40)
    ny: StrictInt = Field(ge=1,le=40)
    tip_force_n: Vector
    tip_moment_nm: FiniteFloat
    extension_m: FiniteFloat | None = None


def grid(p):
    r = frame(p.axis_x,p.axis_y)
    h,k = p.length_m/p.nx,p.width_m/p.ny
    xy = np.array([(i*h,j*k) for i in range(p.nx+1) for j in range(p.ny+1)])
    nodes = p.origin_m + xy @ r[:,:2].T
    stride = p.ny+1
    cells = np.array([[i,i+stride,i+stride+1,i+1] for i in range(p.nx*stride) if (i+1)%stride])
    return nodes,cells,xy


def constitutive(raw,p):
    nodes,cells,xy = grid(p)
    drafts,owners = regions(raw,p.zones,nodes[cells])
    matrices,masses,heights = {},{},[]
    for name,draft in drafts.items():
        req = section_request(draft,[0]*6)
        section = req.origin.section
        if not np.allclose([section.x,section.y],[p.axis_x,p.axis_y],atol=1e-9,rtol=0):
            raise ValueError('Use a common panel frame. Set angles in each stack.')
        a,b,d,z = laminate_stiffness(req)
        heights.append(z[-1]-z[0])
        matrices[name] = np.block([[a,b],[b,d]])
        masses[name] = sum(q.thickness_m*req.materials[q.material].density_kg_m3 for q in req.plies)
    if np.ptp(heights)>1e-10 or min(p.length_m,p.width_m)<20*max(heights):
        raise ValueError('Use equal thickness and spans of at least 20 thicknesses.')
    return matrices,masses,drafts,owners


def hermite(t,h):
    # Endpoint value/slope functions and their first and second physical derivatives.
    return np.array([[1-3*t*t+2*t**3,h*t*(1-t)**2,3*t*t-2*t**3,h*t*t*(t-1)],
                     [6*t*(t-1)/h,1-4*t+3*t*t,6*t*(1-t)/h,3*t*t-2*t],
                     [(12*t-6)/h**2,(6*t-4)/h,(6-12*t)/h**2,(6*t-2)/h]])


def strain_matrix(x,y,h,k):
    hx,hy = hermite(x,h),hermite(y,k)
    b = np.zeros((6,24))
    for n,(i,j) in enumerate(((0,0),(1,0),(1,1),(0,1))):
        a = 6*n
        dx = (2*i-1)*(y if j else 1-y)/h
        dy = (2*j-1)*(x if i else 1-x)/k
        b[:3,a:a+2] = [[dx,0],[0,dy],[dy,dx]]
        for m,(s,t) in enumerate(((0,0),(1,0),(0,1),(1,1))):
            u,v = hx[:,2*i+s],hy[:,2*j+t]
            b[3:,a+2+m] = [-u[2]*v[0],-u[0]*v[2],-2*u[1]*v[1]]
    return b


def quadrature(h,k):
    g,w = np.polynomial.legendre.leggauss(4)
    return [(strain_matrix(x,y,h,k),h*k*w[i]*w[j]/4,x,y)
            for j,y in enumerate((g+1)/2) for i,x in enumerate((g+1)/2)]


def element(matrix,points):
    return sum(weight*b.T @ matrix @ b for b,weight,_,_ in points)
