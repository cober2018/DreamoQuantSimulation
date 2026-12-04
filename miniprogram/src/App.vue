<script>
// 小程序不登录（ZS-145）：只读网关的公开接口
export default {}
</script>

<style>
page { background: #f6f7f9; color: #1c2330; font-size: 28rpx;
  /* 多条线的配色，和网页 --c-series-1～5 同一套（12-04）：五个色相分得开，不用红绿（红绿留给涨跌） */
  --series-1: #0d64d5; --series-2: #d3733c; --series-3: #0997ad; --series-4: #7527a7; --series-5: #eb51a0; }
.card { background: #fff; border-radius: 16rpx; padding: 24rpx; margin: 20rpx; }
.card-title { font-size: 30rpx; font-weight: 600; margin-bottom: 8rpx; }
.card-sub { color: #6b7484; font-size: 24rpx; margin-bottom: 16rpx; }
.grid { display: flex; flex-wrap: wrap; }
.stat { width: 50%; padding: 12rpx 0; }
.stat .label { color: #6b7484; font-size: 24rpx; }
.stat .value { font-size: 36rpx; font-weight: 600; }
.rise { color: #d0342c; }
.fall { color: #1a8f4c; }
.row { display: flex; justify-content: space-between; padding: 14rpx 0; border-bottom: 1rpx solid #eef0f3; }
.muted { color: #6b7484; }
.note { color: #8a5a00; background: #fff6e0; border-radius: 10rpx; padding: 14rpx; margin: 20rpx; font-size: 24rpx; }
.state { text-align: center; padding: 80rpx 20rpx; color: #6b7484; }
.btn { background: #2f5d9b; color: #fff; border-radius: 12rpx; padding: 18rpx; text-align: center; margin-top: 16rpx; }
.btn.ghost { background: #eaf1fb; color: #2f5d9b; }
.tag { margin-left: 10rpx; }
.foot { color: #9aa3b2; font-size: 22rpx; text-align: center; padding: 30rpx 20rpx 60rpx; }
/* 改版（12-03）：紧凑区块和热力色 */
.sec { margin: 16rpx 16rpx 0; background: #fff; border-radius: 16rpx; padding: 18rpx 18rpx 14rpx; }
.sec-head { display: flex; align-items: baseline; justify-content: space-between; margin-bottom: 12rpx; }
.sec-title { font-size: 28rpx; font-weight: 600; }
.sec-sub { color: #9aa3b2; font-size: 20rpx; }
.heat-na { background: #f1f3f6; color: #6b7484; }
.heat-r0 { background: #fdf1ef; color: #b52a22; }
.heat-r1 { background: #fbd9d5; color: #b52a22; }
.heat-r2 { background: #f19a91; color: #fff; }
.heat-r3 { background: #d0342c; color: #fff; }
.heat-f0 { background: #eef8f2; color: #157a40; }
.heat-f1 { background: #cdebd9; color: #157a40; }
.heat-f2 { background: #6cc191; color: #fff; }
.heat-f3 { background: #1a8f4c; color: #fff; }
/* ZM-2：可点处按下反馈，只加在被点的那一层 */
.press { opacity: 0.6; }
.ellipsis { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
</style>
