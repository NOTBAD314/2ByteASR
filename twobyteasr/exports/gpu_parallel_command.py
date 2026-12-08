"""Share hardware devices between independently timestamped FFmpeg output windows."""
def shared_effect_command(commands, *, report_packets=False):
    inputs, graphs, outputs = [], [], []
    vulkan = any('vulkan' in cmd for cmd in commands)
    cuda = any('cuda=fx:0,primary_ctx=1' in cmd for cmd in commands)
    base = commands[0][:commands[0].index('-init_hw_device')]
    if cuda:
        base += ['-init_hw_device','cuda=cleangpu:0,primary_ctx=1']
    if vulkan:
        # Every window names the same Vulkan device; it is not always number 0.
        device = next((word for cmd in commands for word in cmd if str(word).startswith('vulkan=fx:')),
                      'vulkan=fx:0,disable_multiplane=1')
        base += ['-init_hw_device',device,'-filter_hw_device','fx']
    for i,cmd in enumerate(commands):
        end = cmd.index('-i')+2
        args = cmd[min(cmd.index('-hwaccel_device'),cmd.index('-hwaccel')):end]
        if 'cuda' in args:
            args[args.index('-hwaccel_device')+1]='cleangpu'
        inputs.extend(args)
        graph = cmd[cmd.index('-filter_complex')+1]
        graph = graph.replace('[0:v:0]',f'[{i}:v:0]').replace('[fxvideo]',f'[part{i}]')
        graphs.append(graph)
        output = cmd[cmd.index('-map'):]
        output[1] = f'[part{i}]'
        at = output.index('-progress')
        del output[at:at+3]
        if report_packets:
            output[-1:-1]=['-stats_mux_pre:v:0','pipe:1','-stats_mux_pre_fmt:v:0',f'fx{i}='+'{n}']
        outputs.extend(output)
    return (base+['-progress','pipe:1','-nostats','-stats_period','0.1']+inputs+
            ['-filter_complex_threads','2','-filter_complex',';'.join(graphs)]+outputs)
