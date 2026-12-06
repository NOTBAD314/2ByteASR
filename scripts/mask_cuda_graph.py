"""Replay one fixed-shape, unprompted subgraph. Recurrent state stays outside the graph."""
def fixed_shape(fn, ready):
    import torch
    from torch.utils._pytree import tree_flatten, tree_unflatten, tree_map_only
    if not hasattr(torch.cuda,'CUDAGraph') or not hasattr(torch.cuda,'graph'):
        return fn
    graph = spec = signature = static = output = None
    failed = False

    def run(*args, **kwargs):
        nonlocal graph, spec, signature, static, output, failed
        if failed or not ready():
            return fn(*args,**kwargs)
        flat, layout = tree_flatten((args,kwargs))
        key = [(tuple(x.shape),x.dtype,x.device) if torch.is_tensor(x) else x for x in flat]
        if graph is None:
            try:
                static = [x.clone() if torch.is_tensor(x) else x for x in flat]
                sa,sk = tree_unflatten(static,layout)
                graph = torch.cuda.CUDAGraph()
                with torch.cuda.graph(graph):
                    output = fn(*sa,**sk)
                spec,signature = layout,key
            except (RuntimeError,torch.cuda.OutOfMemoryError):
                failed = True
                graph = static = output = None
                return fn(*args,**kwargs)
        elif layout != spec or key != signature:
            return fn(*args,**kwargs)
        else:
            for dest,src in zip(static,flat):
                if torch.is_tensor(src):
                    dest.copy_(src)
        graph.replay()
        # Object pointers and mask logits can survive in memory across frames.
        return tree_map_only(torch.Tensor, lambda t:t.clone(),output)
    return run

