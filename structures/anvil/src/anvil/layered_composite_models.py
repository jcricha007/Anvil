"""Explicit 3-D orthotropic, perfectly bonded laminate panel contracts (SI)."""
import json
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, StrictInt, model_validator
from .models import Record
from .shell_native import NATURAL

Vector = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class Orthotropic3D(Record):
    name: str = Field(min_length=1, max_length=160)
    source: str = Field(min_length=1, max_length=1024)
    E1: FiniteFloat = Field(ge=1,le=1e15)
    E2: FiniteFloat = Field(ge=1,le=1e15)
    E3: FiniteFloat = Field(ge=1,le=1e15)
    nu12: FiniteFloat = Field(ge=-100,le=100)
    nu13: FiniteFloat = Field(ge=-100,le=100)
    nu23: FiniteFloat = Field(ge=-100,le=100)
    G12: FiniteFloat = Field(ge=1,le=1e15)
    G13: FiniteFloat = Field(ge=1,le=1e15)
    G23: FiniteFloat = Field(ge=1,le=1e15)

    @model_validator(mode='after')
    def stable(self):
        matrix = compliance(self)
        scale = np.sqrt(np.diag(matrix))
        if np.linalg.eigvalsh(matrix / np.outer(scale, scale)).min() <= 1e-8:
            raise ValueError('Orthotropic compliance must be positive definite and well conditioned.')
        if max(self.E1,self.E2,self.E3,self.G12,self.G13,self.G23)/min(self.E1,self.E2,self.E3,self.G12,self.G13,self.G23)>1e6:
            raise ValueError('Orthotropic modulus contrast exceeds the supported bound.')
        return self


def compliance(material):
    """Stress [11,22,33,12,13,23] -> engineering strain [e11,e22,e33,2e12,2e13,2e23]."""
    m=material
    result=np.diag([1/m.E1,1/m.E2,1/m.E3,1/m.G12,1/m.G13,1/m.G23])
    result[0,1]=result[1,0]=-m.nu12/m.E1
    result[0,2]=result[2,0]=-m.nu13/m.E1
    result[1,2]=result[2,1]=-m.nu23/m.E2
    return result


def frame(axis_1,axis_2):
    a,b=np.asarray(axis_1,float),np.asarray(axis_2,float)
    if abs(np.linalg.norm(a)-1)>1e-10 or abs(np.linalg.norm(b)-1)>1e-10 or abs(a@b)>1e-10:
        raise ValueError('Frame axes must be explicit orthogonal unit vectors.')
    return np.column_stack((a,b,np.cross(a,b)))


class LayeredPly(Record):
    material_id: str = Field(min_length=1,max_length=80,pattern=r'^[A-Za-z0-9_-]+$')
    thickness_m: FiniteFloat = Field(ge=1e-7,le=1)
    axis_1: Vector
    axis_2: Vector
    through_elements: StrictInt = Field(default=1,ge=1,le=8)

    @model_validator(mode='after')
    def axes(self):
        frame(self.axis_1,self.axis_2)
        return self


class LayeredCompositeCase(Record):
    schema_version: Literal['1.0']='1.0'
    kind: Literal['layered_composite_case']='layered_composite_case'
    units: Literal['SI']='SI'
    name: str = Field(default='Bonded laminate panel',min_length=1,max_length=160)
    length_m: FiniteFloat = Field(ge=1e-6,le=1000)
    width_m: FiniteFloat = Field(ge=1e-6,le=1000)
    nx: StrictInt = Field(ge=1,le=100)
    ny: StrictInt = Field(ge=1,le=40)
    origin_m: Vector=(0.,0.,0.)
    axis_x: Vector=(1.,0.,0.)
    axis_y: Vector=(0.,1.,0.)
    materials: dict[str,Orthotropic3D] = Field(min_length=1,max_length=32)
    plies: list[LayeredPly] = Field(min_length=1,max_length=32)
    tip_force_n: Vector=(0.,0.,0.)
    top_pressure_pa: FiniteFloat=0.

    @model_validator(mode='after')
    def panel(self):
        axes=frame(self.axis_x,self.axis_y)
        if max(abs(v) for v in self.origin_m)>1e6 or max(abs(v) for v in self.tip_force_n)>1e15 or abs(self.top_pressure_pa)>1e15:
            raise ValueError('Coordinates or applied loads exceed supported numerical bounds.')
        if {p.material_id for p in self.plies} != set(self.materials):
            raise ValueError('Every ply must reference one declared material; unused cards are rejected.')
        if self.nx*self.ny*sum(p.through_elements for p in self.plies)>2500:
            raise ValueError('Layered FE exceeds the 2500-element budget.')
        thickness=sum(p.thickness_m for p in self.plies)
        if min(self.length_m,self.width_m,thickness)/max(self.length_m,self.width_m,thickness)<1e-6:
            raise ValueError('Panel dimensions exceed the supported aspect ratio.')
        for ply in self.plies:
            if np.linalg.norm(frame(ply.axis_1,ply.axis_2)[:,2]-axes[:,2])>1e-10:
                raise ValueError('Each ply frame must lie in the panel plane and share its positive normal.')
        if not any(self.tip_force_n) and not self.top_pressure_pa:
            raise ValueError('Provide a nonzero tip force or top pressure.')
        return self


def layered_mesh(case):
    """Conforming C3D20 cells; shared interface nodes impose perfect bonding."""
    axes=frame(case.axis_x,case.axis_y)
    thickness=sum(p.thickness_m for p in case.plies)
    z=[-thickness/2]; owners=[]
    for p,ply in enumerate(case.plies):
        for _ in range(ply.through_elements):
            z.append(z[-1]+ply.thickness_m/ply.through_elements); owners.append(p)
    z=np.array(z); zhalf=np.empty(2*len(z)-1); zhalf[::2]=z; zhalf[1::2]=(z[:-1]+z[1:])/2
    nodes=[]; cells=[]; ply_ids=[]; lookup={}; keys=[]
    for k,p in enumerate(owners):
        for j in range(case.ny):
            for i in range(case.nx):
                row=[]
                for natural in NATURAL.astype(int):
                    key=tuple(np.array((2*i+1,2*j+1,2*k+1))+natural)
                    if key not in lookup:
                        lookup[key]=len(nodes); keys.append(key)
                        local=np.array((key[0]*case.length_m/(2*case.nx),key[1]*case.width_m/(2*case.ny),zhalf[key[2]]))
                        nodes.append(np.asarray(case.origin_m)+axes@local)
                    row.append(lookup[key])
                cells.append(row); ply_ids.append(p)
    return dict(nodes=np.array(nodes),cells=np.array(cells),element_ply=np.array(ply_ids),keys=np.array(keys),z=z)


def layered_loads(case,mesh=None):
    """Consistent eight-node face traction integration, including negative corner weights."""
    mesh=layered_mesh(case) if mesh is None else mesh
    result=np.zeros_like(mesh['nodes']); cells=mesh['cells']; keys=mesh['keys']
    weights=np.array([-1/12]*4+[1/3]*4)
    thickness=sum(p.thickness_m for p in case.plies)
    axes=frame(case.axis_x,case.axis_y)
    for cell in cells:
        # x-positive face; C3D20 corner and edge order around the face.
        face=cell[[1,2,6,5,9,18,13,17]]
        if np.all(keys[face,0]==2*case.nx):
            local=mesh['nodes'][face]@axes
            area=np.ptp(local[:,1])*np.ptp(local[:,2])
            result[face]+=weights[:,None]*np.array(case.tip_force_n)*area/(case.width_m*thickness)
        face=cell[[4,5,6,7,12,13,14,15]]
        if np.all(keys[face,2]==2*(len(mesh['z'])-1)):
            result[face]+=weights[:,None]*(-case.top_pressure_pa*axes[:,2])*(case.length_m/case.nx)*(case.width_m/case.ny)
    return result


def example_case():
    # Synthetic verification card: these are declared 3-D constants, not inferred allowables.
    material=dict(name='Synthetic orthotropic verification material',source='Synthetic numerical fixture; no design allowables',
        E1=82e9,E2=4e9,E3=4e9,nu12=.25,nu13=.25,nu23=.3,G12=2.8e9,G13=2.8e9,G23=1.5e9)
    return LayeredCompositeCase(length_m=.2,width_m=.04,nx=8,ny=2,materials={'verification':material},
        plies=[dict(material_id='verification',thickness_m=.001,axis_1=a,axis_2=b) for a,b in
               [((1,0,0),(0,1,0)),((0,1,0),(-1,0,0)),((0,1,0),(-1,0,0)),((1,0,0),(0,1,0))]],
        tip_force_n=(0,0,-.1))


def validate_layered_composite_document(value):
    if not isinstance(value,dict) or set(value)!={'format','version','request_json'} or value['format']!='anvil-layered-composite-draft' or type(value['version']) is not int or value['version']!=1:
        raise ValueError('Invalid layered composite draft format.')
    if not isinstance(value['request_json'],str) or len(value['request_json'].encode('utf-8'))>32768:
        raise ValueError('Layered composite draft JSON is limited to 32 KiB.')
    return dict(value)


def default_layered_composite_document():
    return dict(format='anvil-layered-composite-draft',version=1,request_json=json.dumps(example_case().model_dump(mode='json'),indent=2))


def case_from_layered_composite_document(value):
    return LayeredCompositeCase.model_validate_json(validate_layered_composite_document(value)['request_json'])
