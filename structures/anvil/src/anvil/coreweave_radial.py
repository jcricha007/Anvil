"""Prescribed inward gauge pressure on the reference cylinder, uniform along its axis."""
from typing import Literal
import numpy as np
from pydantic import Field, FiniteFloat, model_validator
from .coreweave_surface import Sector, axes

_X, _W = np.polynomial.legendre.leggauss(10)


class Radial(Sector):
    version: Literal["coreweave-radial-1"]
    radial_pa: list[tuple[FiniteFloat, FiniteFloat]] = Field(min_length=2, max_length=65)

    @model_validator(mode="after")
    def check_load(self):
        x, q = np.asarray(self.radial_pa).T
        if (x[0] != 0 or x[-1] != self.arc_m or np.any(np.diff(x) <= 0)
                or not np.any(q) or any(self.tip_force_n) or self.tip_moment_nm):
            raise ValueError("Cover the full arc once, in increasing metres, without end actions.")
        if self.arc_m/self.radius_m > np.pi:
            raise ValueError("Use at most a half turn.")
        # Interior breakpoints must be resolved by the structural quadrature.
        nodes = x*self.nx/self.arc_m
        if np.max(abs(nodes-np.round(nodes))) > 1e-8:
            raise ValueError("Align pressure knots with arc grid lines.")
        return self


def chord(p, a, b):
    distance = b-a
    return distance*np.sinc(distance/(2*np.pi*p.radius_m))*axes(p,(a+b)/2)[:,0]


class Distribution:
    def __init__(self, p):
        self.p = p
        self.knots, self.pressure = np.asarray(p.radial_pa).T
        self.basis = axes(p,0)
        self.axis = self.basis[:,1]
        self.lengths = np.linspace(0,p.arc_m,p.nx+1)
        self.tail = np.zeros((p.nx+1,3))
        for i in reversed(range(p.nx)):
            self.tail[i] = self.tail[i+1]+self.segment(*self.lengths[i:i+2])

    def segment(self, a, b):
        s = (a+b+(b-a)*_X)/2
        angle = s/self.p.radius_m
        weights = -self.p.width_m*(b-a)/2*_W*np.interp(s,self.knots,self.pressure)
        return self.basis @ np.array([weights@np.sin(angle), 0., weights@np.cos(angle)])

    def cut(self, s):
        """Global resultant and moment about the cut. All radial lines pass through the axis."""
        if not 0 <= s <= self.p.arc_m:
            raise ValueError("Cut outside sector.")
        end = min(np.searchsorted(self.lengths,s,side="right"),self.p.nx)
        force = self.tail[end]+self.segment(s,self.lengths[end])
        moment = self.p.radius_m*(self.axis * (-axes(self.p,s)[:,0]@force))
        return force,moment

    def loads(self, s):
        force,moment = self.cut(s)
        return np.array([axes(self.p,s)[:,0]@force,self.axis@moment])/self.p.width_m

    def audit(self):
        p = self.p
        force,moment = self.cut(0.)
        # Independent integration by pressure segment rather than by structural cell.
        total = np.zeros(3)
        torque = np.zeros(3)
        for a,b in zip(self.knots,self.knots[1:]):
            for s,w in zip((a+b+(b-a)*_X)/2,_W):
                f = -axes(p,s)[:,2]*np.interp(s,self.knots,self.pressure)*w*(b-a)*p.width_m/2
                total += f
                torque += np.cross(chord(p,0,s),f)
        scale = p.width_m*p.arc_m*max(abs(self.pressure))
        errors = [float(np.linalg.norm(total-force)/scale),
                  float(np.linalg.norm(torque-moment)/(scale*p.arc_m))]
        if not all(x < 1e-4 for x in errors):
            raise ValueError("Curved pressure equilibrium failed.")
        return dict(frame="global, clamp midpoint", force_n=force.tolist(),moment_nm=moment.tolist(),
                    area_m2=p.width_m*p.arc_m,relative_errors=errors,
                    gauge_range_pa=[float(min(self.pressure)),float(max(self.pressure))])

    def external_work(self, data, compliance):
        """Integrate traction against displacement, including motion within each grid cell."""
        p = self.p
        nodes = np.asarray(data["translations_m"])[::p.ny+1]
        angles = np.asarray(data["rotations_rad"])[::p.ny+1]
        points, weights = np.polynomial.legendre.leggauss(4)
        work = 0.
        for i,(a,b) in enumerate(zip(self.lengths,self.lengths[1:])):
            for s,w in zip((a+b+(b-a)*points)/2,weights):
                u = nodes[i]+angles[i]*np.cross(self.axis,chord(p,a,s))
                for t,v in zip((a+s+(s-a)*points)/2,weights):
                    eps,kappa = compliance@self.loads(t)
                    u += (s-a)*v/2*(eps*axes(p,t)[:,0]+kappa*np.cross(self.axis,chord(p,t,s)))
                q = np.interp(s,self.knots,self.pressure)
                work -= q*p.width_m*(b-a)*w/2*(axes(p,s)[:,2]@u)
        return float(work)
