#   pixi run build    (= cmake --preset release && cmake --build --preset release)
# Builds METIS, build_topology, write_mf6_input, write_mf6_outputs, mf6 and mf6_par and installs the
# executables into CMAKE_INSTALL_PREFIX; settings live in CMakePresets.json.
# Any failure is a build failure: no "-"-prefixed link lines, no phantom objects.
cmake_minimum_required(VERSION 3.21)
project(globgm LANGUAGES Fortran)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Debug or Release" FORCE)
endif()

# installed binaries keep the RPATH to the pixi env's netCDF, HDF5 and MPI.
# Linking with it up front means install copies them untouched, so an unchanged
# binary keeps its mtime and Nextflow's cache of the stages that use it.
set(CMAKE_INSTALL_RPATH_USE_LINK_PATH ON)
set(CMAKE_BUILD_WITH_INSTALL_RPATH ON)

find_package(netCDF-Fortran REQUIRED)
find_package(OpenMP REQUIRED COMPONENTS Fortran)
# write_mf6_input calls H5Eset_auto2 itself (per-thread error printing); the HDF5
# netCDF was built against sits next to it, FindHDF5 would need a C compiler
get_target_property(_netcdff netCDF::netcdff LOCATION)
get_filename_component(_netcdf_libdir ${_netcdff} DIRECTORY)
find_library(HDF5_LIB hdf5 PATHS ${_netcdf_libdir} NO_DEFAULT_PATH)
find_library(ZLIB_LIB z PATHS ${_netcdf_libdir} NO_DEFAULT_PATH)
if(NOT HDF5_LIB OR NOT ZLIB_LIB)
  message(FATAL_ERROR "libhdf5 and libz not found next to ${_netcdff}")
endif()

# METIS 5.1.0 with IDXTYPEWIDTH 64. metis_module.f90 passes int64 indices and
# real32 weights, so a library of any other width links and partitions wrong;
# the patch step fails unless metis.h ends up with exactly those widths.
include(ExternalProject)
set(METIS_PREFIX ${CMAKE_BINARY_DIR}/metis)
set(METIS_LIB ${METIS_PREFIX}/lib/libmetis.a)
ExternalProject_Add(metis_ext
  URL https://src.fedoraproject.org/repo/pkgs/metis/metis-5.1.0.tar.gz/5465e67079419a69e0116de24fce58fe/metis-5.1.0.tar.gz
  URL_HASH MD5=5465e67079419a69e0116de24fce58fe
  DOWNLOAD_EXTRACT_TIMESTAMP TRUE
  PATCH_COMMAND sed -i "s/^#define IDXTYPEWIDTH 32/#define IDXTYPEWIDTH 64/" include/metis.h
    COMMAND grep -q "^#define IDXTYPEWIDTH 64" include/metis.h
    COMMAND grep -q "^#define REALTYPEWIDTH 32" include/metis.h
  CMAKE_ARGS -DCMAKE_BUILD_TYPE=Release -DGKLIB_PATH=<SOURCE_DIR>/GKlib -DSHARED=OFF
    -DCMAKE_INSTALL_PREFIX=${METIS_PREFIX} -DCMAKE_POLICY_VERSION_MINIMUM=3.5
  BUILD_BYPRODUCTS ${METIS_LIB}
)

set(CMAKE_RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/bin)
set(CMAKE_ARCHIVE_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}/lib)
set(CMAKE_Fortran_MODULE_DIRECTORY ${CMAKE_BINARY_DIR}/mod)

if(CMAKE_Fortran_COMPILER_ID STREQUAL "GNU")
  add_compile_options(-ffree-line-length-none -fbacktrace)
  set(CMAKE_Fortran_FLAGS_DEBUG   "-O2 -g -fcheck=bounds")
  set(CMAKE_Fortran_FLAGS_RELEASE "-O3")
elseif(CMAKE_Fortran_COMPILER_ID MATCHES "Intel")
  set(CMAKE_Fortran_FLAGS_DEBUG   "-O2 -g -check bounds -traceback")
  set(CMAKE_Fortran_FLAGS_RELEASE "-O3")
else()
  message(FATAL_ERROR "Unsupported Fortran compiler: ${CMAKE_Fortran_COMPILER_ID}")
endif()

# --- shared library of modules -------------------------------------------
add_library(globgm_lib STATIC
  _library/raster_io.f90
  _library/cfn_mod.f90
  _library/utils_mod.f90
  _library/metis_enum_5.1.0.f90
  _library/metis_module.f90
)
add_dependencies(globgm_lib metis_ext)
target_link_libraries(globgm_lib PUBLIC netCDF::netcdff ${METIS_LIB})
target_include_directories(globgm_lib PUBLIC ${CMAKE_Fortran_MODULE_DIRECTORY})

# --- tools ---------------------------------------------------------------
add_executable(build_topology build_topology/build_topology.f90)
target_link_libraries(build_topology PRIVATE globgm_lib)

# write_mf6_input writes its models with OpenMP threads and inflates the forcing
# rasters chunk by chunk on them (chunk_io.f90); the other tools stay serial
add_executable(write_mf6_input write_mf6_input/chunk_io.f90 write_mf6_input/mf6_module.f90 write_mf6_input/write_mf6_input.f90)
target_link_libraries(write_mf6_input PRIVATE globgm_lib OpenMP::OpenMP_Fortran ${HDF5_LIB} ${ZLIB_LIB})

add_executable(write_mf6_outputs write_mf6_outputs/mf6_post_module.f90 write_mf6_outputs/write_mf6_outputs.f90)
target_link_libraries(write_mf6_outputs PRIVATE globgm_lib)

# --- MODFLOW 6 (mf6, mf6_par) ----------------------------------------------
add_subdirectory(mf6)

install(TARGETS build_topology write_mf6_input write_mf6_outputs mf6 mf6_par RUNTIME DESTINATION .)
