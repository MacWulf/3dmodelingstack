import os,runpy,sys
import torch
from box import Box
os.environ['TORCH_FORCE_WEIGHTS_ONLY_LOAD']='1'
sys.path.insert(0,os.getcwd())
with torch.serialization.safe_globals([Box]):
 runpy.run_path('run.py',run_name='__main__')
