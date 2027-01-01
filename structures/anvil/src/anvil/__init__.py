"""ANVIL's public, UI-independent API. Importing it never opens a window."""

from .models import AnalysisCase, AnalysisResult, CaseError, SolveError
from .service import solve_case
from .inspection import ElementProbe, probe_element, locate_element
from .reporting import summarize_result
from .studies import StudyRequest, run_mesh_study

from .mesh import MeshDefinition
from .gmsh_import import import_gmsh
from .regions import MeshProject, RegionSetup, build_region_case

from .refinement import refine_project
from .project_studies import ProjectStudyRequest, run_project_study

from .archives import LoadedRun, read_run
from .mystran import export_mystran, render_mystran_deck
from .mystran_elements import read_element_f06
from .mystran_native import NativeCheck, NativeCheckError, check_mystran, read_nodal_punch, read_nodal_f06

from .geometry import GeometryRequest, GeometryMesh, GeometryMeshError, generate_geometry_mesh, geometry_setup

from .beams import BeamCantilever, RectangularBeamSection, beam_reference
from .mystran_beams import export_beam, render_beam_deck, check_mystran_beam

from .beam_archives import BeamNodalResult, LoadedBeamRun, read_beam_run, export_beam_run, export_beam_csv

__version__ = "0.41.0"
__all__ = ["BeamNodalResult", "LoadedBeamRun", "read_beam_run", "export_beam_run", "export_beam_csv", "BeamCantilever", "RectangularBeamSection", "beam_reference", "export_beam", "render_beam_deck", "check_mystran_beam", "GeometryRequest", "GeometryMesh", "GeometryMeshError", "generate_geometry_mesh", "geometry_setup", "ElementProbe", "probe_element", "locate_element", "AnalysisCase", "AnalysisResult", "CaseError", "SolveError", "solve_case",
           "summarize_result", "StudyRequest", "run_mesh_study", "MeshDefinition", "import_gmsh", "MeshProject", "RegionSetup", "build_region_case", "refine_project", "ProjectStudyRequest", "run_project_study", "LoadedRun", "read_run", "export_mystran", "render_mystran_deck", "NativeCheck", "NativeCheckError", "check_mystran", "read_nodal_punch", "read_nodal_f06", "read_element_f06"]

# Advanced native workflows share versioned records and require no desktop.
from .structural import StructuralCase,StructuralSupport,StructuralLoad,FrameMember,render_structural_deck
from .thermal import ThermalCase,TemperatureCondition,write_elmer_input,solve_thermal
from .engineering_runs import solve_structural,read_engineering_run,copy_engineering_run,export_engineering_csv
from .transfer import PressureSurface,transfer_pressure,transfer_temperature
from .beam_archives import export_beam_elements_csv
__all__ += ['StructuralCase','StructuralSupport','StructuralLoad','FrameMember','render_structural_deck','ThermalCase','TemperatureCondition','write_elmer_input','solve_thermal','solve_structural','read_engineering_run','copy_engineering_run','export_engineering_csv','PressureSurface','transfer_pressure','transfer_temperature','export_beam_elements_csv']

# Optional 3D operations import native/viewer packages only when called.
from .solids import SolidGeometry,SolidMesh,SolidCase,SolidSupport,SolidForce,SolidSurfaceLoad
from .solid_meshing import mesh_solid
from .calculix import solve_solid,export_solid_input
from .solid_archives import read_solid_run,copy_solid_run,export_solid_csv
__all__ += ['SolidGeometry','SolidMesh','SolidCase','SolidSupport','SolidForce','SolidSurfaceLoad','mesh_solid','solve_solid','export_solid_input','read_solid_run','copy_solid_run','export_solid_csv']

from .coupling import CouplingReference,probe_coupling_runtime,run_coupling_reference,read_coupling_run
__all__ += ['CouplingReference','probe_coupling_runtime','run_coupling_reference','read_coupling_run']

from .cad_import import CadOptions, inspect_cad
from .interchange import InterchangeRequest, import_interchange, read_interchange
from .workflow import ExchangeArtifact, WorkflowProject, WorkflowSystem, WorkflowLink
__all__ += ['CadOptions','inspect_cad','InterchangeRequest','import_interchange','read_interchange','ExchangeArtifact','WorkflowProject','WorkflowSystem','WorkflowLink']

from .solid_eigen import SolidEigenRequest, solve_eigen, export_eigen_input
from .solid_nonlinear import SolidNonlinearRequest, PlasticPoint, solve_nonlinear, export_nonlinear_input
from .nonlinear_archives import read_nonlinear_run, copy_nonlinear_run, export_nonlinear_csv, export_nonlinear_vtu
__all__ += ['SolidNonlinearRequest', 'PlasticPoint', 'solve_nonlinear', 'export_nonlinear_input', 'read_nonlinear_run', 'copy_nonlinear_run', 'export_nonlinear_csv', 'export_nonlinear_vtu']
from .eigen_archives import read_eigen_run, copy_eigen_run, export_eigen_csv, export_eigen_vtu
__all__ += ['SolidEigenRequest', 'solve_eigen', 'export_eigen_input', 'read_eigen_run', 'copy_eigen_run', 'export_eigen_csv', 'export_eigen_vtu']

from .nonlinear_studies import NonlinearStudyRequest, run_nonlinear_study
from .nonlinear_study_archives import read_nonlinear_study, export_nonlinear_study_csv
__all__ += ['NonlinearStudyRequest', 'run_nonlinear_study', 'read_nonlinear_study', 'export_nonlinear_study_csv']

from .assemblies import BondedAssemblyCase, AssemblyBody, BondedInterface, solve_assembly, export_assembly_input
from .assembly_meshing import BondedBarRequest, BondedBarSegment, mesh_bonded_bar, run_bonded_bar
from .assembly_archives import read_assembly_run, export_assembly_csv, export_assembly_vtu
__all__ += ['BondedAssemblyCase', 'AssemblyBody', 'BondedInterface', 'solve_assembly', 'export_assembly_input', 'BondedBarRequest', 'BondedBarSegment', 'mesh_bonded_bar', 'run_bonded_bar', 'read_assembly_run', 'export_assembly_csv', 'export_assembly_vtu']

from .thermal_solids import SolidThermalCase, ThermalSolidBody, SolidTemperature, SolidHeatFlux, SolidConvection
from .thermal_solid_meshing import ThermalBarRequest, ThermalBarSegment, mesh_thermal_bar, run_thermal_bar
from .thermal_solid_native import solve_thermal_solid, export_thermal_solid_input
from .thermal_solid_archives import read_thermal_solid_run, export_thermal_solid_csv, export_thermal_solid_vtu
__all__ += ['SolidThermalCase', 'ThermalSolidBody', 'SolidTemperature', 'SolidHeatFlux', 'SolidConvection', 'ThermalBarRequest', 'ThermalBarSegment', 'mesh_thermal_bar', 'run_thermal_bar', 'solve_thermal_solid', 'export_thermal_solid_input', 'read_thermal_solid_run', 'export_thermal_solid_csv', 'export_thermal_solid_vtu']

from .thermoelastic_solids import ThermoelasticSetup, ThermoelasticCase, ThermoelasticBody, prepare_thermoelastic_case, solve_thermoelastic, export_thermoelastic_input
from .thermoelastic_archives import read_thermoelastic_run, export_thermoelastic_csv, export_thermoelastic_vtu
__all__ += ["ThermoelasticSetup", "ThermoelasticCase", "ThermoelasticBody", "prepare_thermoelastic_case", "solve_thermoelastic", "export_thermoelastic_input", "read_thermoelastic_run", "export_thermoelastic_csv", "export_thermoelastic_vtu"]

from .modal_studies import ModalStudyRequest, run_modal_study
from .modal_study_archives import read_modal_study, export_modal_study_csv
__all__ += ["ModalStudyRequest", "run_modal_study", "read_modal_study", "export_modal_study_csv"]

from .prestressed_modal import PrestressedModalRequest, request_from_preload, solve_prestressed_modal, export_prestressed_input
from .prestressed_archives import read_prestressed_run
__all__ += ["PrestressedModalRequest", "request_from_preload", "solve_prestressed_modal", "export_prestressed_input", "read_prestressed_run"]
