"""Geometria de PNG lógico e área cliente física, sem redimensionar a imagem."""

def native_mapping(size,window):
    iw,ih=size;pw,ph=window['w'],window['h']
    if (iw,ih)==(pw,ph):
        basis='client_pixels';percent=100
    else:
        percent=window.get('monitor_scale_percent')
        if (not isinstance(percent,int) or isinstance(percent,bool) or not 100<=percent<=500
                or abs(iw*percent/100-pw)>1 or abs(ih*percent/100-ph)>1):
            raise ValueError(f'Print nativo {iw}x{ih}; área cliente {pw}x{ph}; escala do monitor {percent or "indisponível"}%. '
                             'As dimensões não correspondem à escala informada pelo Windows. Confira a interface completa; '
                             'Only Capture Game Window deve estar desmarcado. Nenhuma escala será adivinhada.')
        basis='GetScaleFactorForMonitor'
    return {'image_size':[iw,ih],'physical_client_size':[pw,ph],
            'monitor_scale_percent':window.get('monitor_scale_percent'),
            'applied_scale_percent':percent,'basis':basis,'coordinates':'normalized_client'}
