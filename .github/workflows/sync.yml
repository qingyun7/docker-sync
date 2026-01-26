name: Get Download Link for Xunlei
on: workflow_dispatch

jobs:
  download_job:
    runs-on: ubuntu-latest
    steps:
      - name: Pull and Save Image
        run: |
          echo "正在从 Docker Hub 拉取 8GB 镜像..."
          docker pull rocm/pytorch:latest
          echo "正在打包镜像为 tar 文件..."
          docker save rocm/pytorch:latest -o rocm_pytorch.tar
          
      - name: Upload to Gofile (适合大文件)
        run: |
          # Gofile 是目前少数支持 8GB+ 且下载较快的匿名空间
          echo "正在上传到 Gofile，请稍等..."
          curl -F "file=@rocm_pytorch.tar" https://store1.gofile.io/uploadFile
