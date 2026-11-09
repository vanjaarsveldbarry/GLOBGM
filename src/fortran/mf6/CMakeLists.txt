# The parallel MODFLOW 6 fork at the pinned commit: the only mf6 that reads
# mf6ggm's packed binary input (design.md, "Non-goals"). mf6_serial.patch makes
# its serial (#else) branches compile. Cloned into <build>/_deps once.
include(FetchContent)
FetchContent_Declare(mf6fork
  GIT_REPOSITORY https://github.com/verkaik/modflow6-parallel.git
  GIT_TAG 7dcb61e3511102638e1e2344e2e380ad4da70219
  PATCH_COMMAND git apply ${CMAKE_CURRENT_SOURCE_DIR}/mf6_serial.patch
  UPDATE_DISCONNECTED TRUE
)
FetchContent_MakeAvailable(mf6fork)

# every source under src/ is part of mf6; CMake orders them by their modules
file(GLOB_RECURSE MF6_SRC CONFIGURE_DEPENDS
  ${mf6fork_SOURCE_DIR}/src/*.f90 ${mf6fork_SOURCE_DIR}/src/*.fpp)

# the fork stays at -O2 in Release, as the original GLOBGM build had it
set(CMAKE_Fortran_FLAGS_RELEASE "-O2")

find_package(MPI REQUIRED COMPONENTS Fortran)

add_executable(mf6 ${MF6_SRC})
add_executable(mf6_par ${MF6_SRC})
target_compile_definitions(mf6_par PRIVATE MPI_PARALLEL)
target_link_libraries(mf6_par PRIVATE MPI::MPI_Fortran)
if(CMAKE_Fortran_COMPILER_ID STREQUAL "GNU")
  target_compile_options(mf6_par PRIVATE -fallow-argument-mismatch)
endif()

# both builds define the same modules, so each gets its own module directory
foreach(t mf6 mf6_par)
  set_target_properties(${t} PROPERTIES
    Fortran_PREPROCESS ON
    Fortran_MODULE_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}/mod_${t})
endforeach()
