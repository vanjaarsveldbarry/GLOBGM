include { preprocess_inputs; build_topology; phase as ss; phase as spu; phase as tr } from './stages'

def python_src(name) { "${projectDir.parent.parent}/src/python/${name}" }

def generate_configs() {
  def p = ['python', python_src('globgm_config.py'), params.config, params.output].execute()
  p.waitForProcessOutput(System.out, System.err)
  if (p.exitValue() != 0) error('globgm_config.py failed')
  new groovy.json.JsonSlurper().parse(file("${params.output}/config/params.json"))
}

workflow {
  main:
  def config = generate_configs()

  preprocess_inputs([fields: config.fields, subbasins: config.subbasins],
    files(python_src('{globgm_raster,make_subbasins,make_d_top_2,make_fields}.py')))
  def fields = preprocess_inputs.out.fields

  build_topology(config.build_topology + [window: config.fields.window],
    preprocess_inputs.out.subbasins, preprocess_inputs.out.d_top_2,
    file("${config.binaries}/build_topology"))
  def topology = build_topology.out.topology

  def previous = ss(config, 'steady-state', topology, fields, [])
  if ('spin-up' in config.phases)
    previous = spu(config, 'spin-up', topology, fields, previous)
  if ('transient' in config.phases)
    tr(config, 'transient', topology, fields, previous)

  onComplete:
  if (workflow.profile.tokenize(',').contains('slurm')) {
    def p = ['python', python_src('job_stats.py'), params.logs].execute()
    p.waitForProcessOutput(System.out, System.err)
    if (p.exitValue() != 0) log.warn('job_stats.py failed')
  }
}
