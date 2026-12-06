process preprocess_inputs {
  publishDir "${params.output}/preprocess_inputs", mode: 'link', pattern: '{*.nc,fields}'
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    val c
    path tools, stageAs: 'tools/*'
  output:
    path 'subbasins.nc', emit: subbasins
    path 'd_top_2.nc', emit: d_top_2
    path 'fields', emit: fields
    path '*.log'
  script:
  def cfg = "'${groovy.json.JsonOutput.toJson(c)}'"
  """
  python tools/make_subbasins.py ${cfg} subbasins.nc > make_subbasins.log 2>&1 \\
    || { tail -n 40 make_subbasins.log >&2; exit 1; }
  python tools/make_d_top_2.py ${cfg} d_top_2.nc > make_d_top_2.log 2>&1 \\
    || { tail -n 40 make_d_top_2.log >&2; exit 1; }
  python tools/make_fields.py ${cfg} fields > make_fields.log 2>&1 \\
    || { tail -n 40 make_fields.log >&2; exit 1; }
  """
}

process build_topology {
  publishDir params.output, mode: 'link', pattern: 'build_topology'
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    val c
    path cat
    path d_top_2
    path exe, stageAs: 'build_topology.exe'
  output:
    path 'build_topology', emit: topology
    path '*.log'
  script:
  """
  mkdir -p build_topology
  ./build_topology.exe build_topology/map_glob ${cat} ${d_top_2} \\
    ${c.layer_threshold} ${c.max_neighbours} ${c.window.join(' ')} > build_topology.log 2>&1 \\
    || { tail -n 40 build_topology.log >&2; exit 1; }
  """
}

process write_mf6_input {
  tag "${run}"
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    path topology
    path fields, stageAs: 'fields'
    tuple val(run), val(phase)
    path inp
    path model_inp
    val args
    path exe
  output:
    path "${phase}", emit: tree
    path '*.log'
  script:
  """
  mkdir ${phase}
  ./${exe} ${inp} ${args} > write_mf6_input.${phase}.log 2>&1 \\
    || { tail -n 40 write_mf6_input.${phase}.log >&2; exit 1; }
  """
}

process run_mf6 {
  tag "${phase}/${sol}"
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    path tree, stageAs: 'input'
    path strt
    val phase
    tuple val(sol), val(np), val(nam)
    val c
    path exe
  output:
    path "${phase}/models/run_output_bin/*", emit: bin
    path "${phase}/models/run_output_lst/*", emit: lst
    path "${phase}/solutions/run_output/*", emit: sim
    path '*.log'
  script:
  def launch = c.mode == 'par' ? "mpirun -np ${np} ${c.mpirun_args}" : ''
  def log = "mf6.${phase}.${sol}.log"
  """
  cp -RLl input ${phase}
  { (cd ${phase}/solutions/run_output && ${launch} ../../../${exe} -s ../run_input/${nam}) > ${log} 2>&1 \\
    && grep -q 'Normal termination' ${log}; } || { tail -n 40 ${log} >&2; exit 1; }
  """
}

process merge_mf6_output {
  tag "${phase}"
  publishDir "${params.output}/run_mf6", mode: 'link'
  input:
    path tree, stageAs: 'input'
    path bin, stageAs: 'bin/*'
    path lst, stageAs: 'lst/*'
    path sim, stageAs: 'sim/*'
    val phase
  output:
    path "${phase}"
  script:
  """
  cp -RLl input ${phase}
  cp -RLl bin/. ${phase}/models/run_output_bin/
  cp -RLl lst/. ${phase}/models/run_output_lst/
  cp -RLl sim/. ${phase}/solutions/run_output/
  """
}

process write_mf6_outputs {
  tag "${run} ${inp.baseName}"
  publishDir "${params.output}/write_mf6_outputs", mode: 'link', pattern: '*.nc',
    saveAs: { f -> phase == 'steady-state' ? "${phase}/${f.replaceFirst(/\.\d{8}_l/, '_l')}" : "${phase}/${f}" }
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    path tree
    path fields, stageAs: 'fields'
    tuple val(run), val(phase)
    path inp
    path exe
  output:
    path '*.nc'
    path '*.log'
  script:
  """
  ./${exe} ${inp} > ${inp.baseName}.log 2>&1 \\
    || { tail -n 40 ${inp.baseName}.log >&2; exit 1; }
  """
}

def binary(config, name) { file("${config.binaries}/${name}") }
def config_file(name) { file("${params.output}/config/${name}") }

def nam_suffix(config, phase_name) {
  if (phase_name == 'steady-state') return 'ic_sh0'
  if (phase_name == 'spin-up') return 'spu'
  return 'spin-up' in config.phases ? 'ic_spu' : 'ic_ss'
}

def solution(nam) {
  def dd = nam.readLines()*.trim().find { line -> line.startsWith('DOMAIN_DECOMPOSITION') }
  def ranks = dd ? dd.tokenize()[1] as int : 1
  [nam.name.tokenize('.')[0], ranks, nam.name]
}

workflow phase {
  take:
    config
    phase_name
    topology
    fields
    prev_tree
  main:
    def sim = config.sim[phase_name]

    write_mf6_input(topology, fields, [sim, phase_name],
      config_file("write_mf6_input_${sim}.inp"), config_file("mf6_model_${sim}.inp"),
      config.write_mf6_input.args, binary(config, 'write_mf6_input'))
    def tree = write_mf6_input.out.tree

    def nam = nam_suffix(config, phase_name)
    def solutions = tree
      .flatMap { dir -> files("${dir}/solutions/run_input/s*.${config.run_mf6.mode}.mfsim.${nam}.nam") }
      .map { f -> solution(f) }
    def mf6_exe = binary(config, config.run_mf6.mode == 'par' ? 'mf6_par' : 'mf6')
    run_mf6(tree, prev_tree, phase_name, solutions, config.run_mf6, mf6_exe)

    merge_mf6_output(tree, run_mf6.out.bin.collect(), run_mf6.out.lst.collect(), run_mf6.out.sim.collect(), phase_name)

    if (phase_name in config.write_mf6_outputs.phases) {
      def post_inps = channel.fromList(config.write_mf6_outputs.inps[phase_name]).map { inp -> config_file(inp) }
      write_mf6_outputs(merge_mf6_output.out, fields, [sim, phase_name], post_inps, binary(config, 'write_mf6_outputs'))
    }
  emit:
    merge_mf6_output.out
}
