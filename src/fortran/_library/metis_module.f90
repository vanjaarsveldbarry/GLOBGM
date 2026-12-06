module metis_module
  ! -- modules
  use, intrinsic :: iso_fortran_env , only: error_unit, output_unit, &
    i4b => int32, i8b => int64, r4b => real32, r8b => real64
  use metis_enum
  
  implicit none
  
  private
  
  integer(i4b), parameter :: mxslen = 1024
  
  real(r4b) :: tolimbal = 1.00001  ! load imbalance tolerance; write_mf6_input sets it from its .inp
  public :: tolimbal
  logical :: lump = .false.
  logical :: lump_indep = .false.
  real(r8b), parameter :: DZERO = 0.D0
  
  type tMetis
    ! locals (METIS arguments, see manual p. 26)
    !integer(kind=i4b),               pointer :: nvtxs  => null() ! number of vertices in the graph
    !integer(kind=i4b),               pointer :: ncon   => null() ! number of balancing constraints
    !integer(kind=i4b), dimension(:), pointer :: xadj   => null() ! adjacency structure of the graph
    !integer(kind=i4b), dimension(:), pointer :: adjncy => null() ! adjacency structure of the graph
    !integer(kind=i4b), dimension(:), pointer :: vwgt   => null() ! the weights of the vertices (dim: nvtxs)
    !integer(kind=i4b), dimension(:), pointer :: vsize  => null() ! size of vertices for computing the total communication volume (dim: nvtxs)
    !integer(kind=i4b), dimension(:), pointer :: adjwgt => null() ! weights of the edges
    !integer(kind=i4b),               pointer :: nparts => null() ! the number of partitions in the graph
    !real(kind=r4b)   , dimension(:), pointer :: tpwgts => null() ! desired weight for each partition and constraint (dim: nparts*ncon)
    !real(kind=r4b)   , dimension(:), pointer :: ubvec  => null() ! allowed load imbalance for each constraint (dim: ncon)
    !integer(kind=i4b), dimension(:), pointer :: opts   => null() ! option array (options in METIS manual, length METIS_NOPTIONS)
    !integer(kind=i4b),               pointer :: objval => null() ! edge-cut ot total communication volume
    !integer(kind=i4b), dimension(:), pointer :: part   => null() ! partition vector of the graph (dim: nvtxs)
    
    integer(kind=i8b),               pointer :: nvtxs  => null() ! number of vertices in the graph
    integer(kind=i8b),               pointer :: ncon   => null() ! number of balancing constraints
    integer(kind=i8b), dimension(:), pointer :: xadj   => null() ! adjacency structure of the graph
    integer(kind=i8b), dimension(:), pointer :: adjncy => null() ! adjacency structure of the graph
    integer(kind=i8b), dimension(:), pointer :: vwgt   => null() ! the weights of the vertices (dim: nvtxs)
    integer(kind=i8b), dimension(:), pointer :: vsize  => null() ! size of vertices for computing the total communication volume (dim: nvtxs)
    integer(kind=i8b), dimension(:), pointer :: adjwgt => null() ! weights of the edges
    integer(kind=i8b),               pointer :: nparts => null() ! the number of partitions in the graph
    real(kind=r4b)   , dimension(:), pointer :: tpwgts => null() ! desired weight for each partition and constraint (dim: nparts*ncon)
    real(kind=r4b)   , dimension(:), pointer :: ubvec  => null() ! allowed load imbalance for each constraint (dim: ncon)
    integer(kind=i8b), dimension(:), pointer :: opts   => null() ! option array (options in METIS manual, length METIS_NOPTIONS)
    integer(kind=i8b),               pointer :: objval => null() ! edge-cut ot total communication volume
    integer(kind=i8b), dimension(:), pointer :: part   => null() ! partition vector of the graph (dim: nvtxs)
    !
    real(r8b), pointer :: totload => null()
    real(r8b), pointer :: imbal   => null()
    !
    integer(i4b), dimension(:), pointer :: idmap    => null()
    integer(i4b), dimension(:), pointer :: idmapinv => null()
    
  contains
    procedure :: init            => metis_init
    procedure :: set_opts        => metis_set_opts
    procedure :: recur           => metis_recursive
    procedure :: kway            => metis_kway
    procedure :: clean           => metis_clean
    procedure :: calc_imbal      => metis_calc_imbal
    procedure :: check_empty     => metis_check_empty
  end type tMetis
  
  public :: tMetis
  
  save
  
contains
  
  subroutine metis_init(this, load, nparts)
! ******************************************************************************
! ******************************************************************************
!
!    SPECIFICATIONS:
! ------------------------------------------------------------------------------
!
    ! -- dummy
    class(tMetis) :: this
    integer(i4b), dimension(:,:), intent(in) :: load
    integer(i4b), intent(in) :: nparts
    ! -- local
    integer(i4b), parameter :: inorth = 1, isouth = 2, iwest = 3, ieast = 4
    !
    integer(i4b) :: nc, nr, ic, ir, nja, n, m, i
    integer(i4b), dimension(:,:), allocatable :: iwrk
    integer(i4b), dimension(3,4) :: inbr
! ------------------------------------------------------------------------------
  
    allocate(this%nparts)
    this%nparts = nparts
    !
    nc = size(load,1); nr = size(load,2)
    !
    allocate(this%nvtxs)
    this%nvtxs = 0
    do ir = 1, nr
      do ic = 1, nc
        if (load(ic,ir) > 0.) then
          this%nvtxs = this%nvtxs + 1
        end if
      end do
    end do
    !
    allocate(this%vwgt(this%nvtxs))
    allocate(this%vsize(this%nvtxs))
    allocate(this%part(this%nvtxs))
    allocate(this%xadj(this%nvtxs+1))
    nja = 4*this%nvtxs
    allocate(this%adjncy(nja))
    allocate(this%adjwgt(nja))
    this%part = 0
    !
    allocate(this%ncon)
    this%ncon = 1
    allocate(this%tpwgts(this%nparts*this%ncon))
    allocate(this%ubvec(this%ncon))
    !
    ! set vertex weights
    n = 0
    do ir = 1, nr
      do ic = 1, nc
        if (load(ic,ir) > 0) then
          n = n + 1
          this%vwgt(n) = load(ic,ir)
        endif
      end do
    end do
    !
    this%ubvec(1) = tolimbal
    this%tpwgts = 1./real(this%nparts)
    this%vsize = 1
    !
    allocate(iwrk(nc,nr))
    n = 0
    do ir = 1, nr
      do ic = 1, nc
        if (load(ic,ir) > 0.) then
          n = n + 1
          iwrk(ic,ir) = n
        else
          iwrk(ic,ir) = 0
        end if
      end do
    end do
    !
    ! fill xadj and adjncy
    this%xadj(1) = 0
    n = 1
    m = 0
    do ir = 1, nr
      do ic = 1, nc
        if (iwrk(ic,ir) /= 0) then
          inbr = 0
          ! north
          if (ir > 1) then
            inbr(1,inorth) = iwrk(ic,ir-1)
          endif
          ! south
          if (ir < nr) then
            inbr(1,isouth) = iwrk(ic,ir+1)
          endif
          ! west
          if (ic > 1) then
            inbr(1,iwest)  = iwrk(ic-1,ir)
          endif
          ! east
          if (ic < nc) then
            inbr(1,ieast) = iwrk(ic+1,ir)
          endif
          n = n + 1
          this%xadj(n) = this%xadj(n-1)
          do i = 1, 4
            if (inbr(1,i) > 0) then
              m = m + 1
              this%adjncy(m) = inbr(1,i) - 1
              this%xadj(n) = this%xadj(n) + 1
              this%adjwgt(m) = 1
            end if
          end do
        end if
      end do
    end do
    deallocate(iwrk)
     
  end subroutine metis_init
  
  subroutine metis_set_opts(this, niter_in, contig_in)
! ******************************************************************************
! ******************************************************************************
!
!    SPECIFICATIONS:
! ------------------------------------------------------------------------------
!
    ! -- dummy
    class(tMetis) :: this
    integer(i8b), intent(in), optional :: niter_in
    integer(i8b), intent(in), optional :: contig_in
    ! -- local
    integer(i8b), parameter :: niter    = 100      ! number of iterations for the refinement algorithms at each stage of the uncoarsening process.
    integer(i8b), parameter :: contig   = 1        ! try to produce partitions that are contiguous
    
! ------------------------------------------------------------------------------
   if (.not.associated(this%opts)) then
     allocate(this%opts(METIS_NOPTIONS))
   end if
   !
   call METIS_SetDefaultOptions(this%opts)
   !this%opts(METIS_OPTION_DBGLVL) = METIS_DBG_INFO
   !
   if (present(niter_in)) then
     this%opts(METIS_OPTION_NITER) = niter_in
   else
     this%opts(METIS_OPTION_NITER) = niter
   end if
   !
   if (present(contig_in)) then
     this%opts(METIS_OPTION_CONTIG) = contig_in
   else
     this%opts(METIS_OPTION_CONTIG) = contig
   end if
  end subroutine metis_set_opts
  
  subroutine metis_recursive(this)
! ******************************************************************************
! ******************************************************************************
!
!    SPECIFICATIONS:
! ------------------------------------------------------------------------------
!
    ! -- dummy
    class(tMetis) :: this
    ! -- local
    character(len=mxslen) :: s
    logical :: lempty
! ------------------------------------------------------------------------------
    if (.not.associated(this%objval)) then
      allocate(this%objval)
    end if
    write(s,*) this%nparts
    write(*,'(a)') 'Begin calling METIS using recursive bisection for '// &
      trim(adjustl(s))//' parts...'
    call METIS_PARTGRAPHRECURSIVE(this%nvtxs, this%ncon, this%xadj, this%adjncy, &
      this%vwgt, this%vsize, this%adjwgt, this%nparts, this%tpwgts, this%ubvec,  &
      this%opts, this%objval, this%part)
    
    call this%check_empty(lempty)
    if (lempty) then
      ! try 1
      write(*,*) 'Error, empty partition detected.'
      stop 1
    end if
    call this%calc_imbal()
    
  end subroutine metis_recursive

  subroutine metis_kway(this)
! ******************************************************************************
! ******************************************************************************
!
!    SPECIFICATIONS:
! ------------------------------------------------------------------------------
!
    ! -- dummy
    class(tMetis) :: this
    ! -- local
    character(len=mxslen) :: s
    logical :: lempty
! ------------------------------------------------------------------------------
    if (.not.associated(this%objval)) then
      allocate(this%objval)
    end if
    write(s,*) this%nparts
    write(*,'(a)') 'Begin calling METIS using KWAY for '// &
      trim(adjustl(s))//' parts...'
    call METIS_PARTGRAPHKWAY( this%nvtxs, this%ncon, this%xadj, this%adjncy,    &
      this%vwgt, this%vsize, this%adjwgt, this%nparts, this%tpwgts, this%ubvec, &
      this%opts, this%objval, this%part)
    
    call this%check_empty(lempty)
    if (lempty) then
      ! try 1
      write(*,*) 'Error, empty partition detected.'
      stop 1
    end if
    call this%calc_imbal()
    
  end subroutine metis_kway
  
  subroutine metis_check_empty(this, lempty)
! ******************************************************************************
! ******************************************************************************
!
!    SPECIFICATIONS:
! ------------------------------------------------------------------------------
!
    ! -- dummy
    class(tMetis) :: this
    logical, intent(out) :: lempty
    ! -- local
    integer(i4b) :: i, j
    integer(i4b), dimension(:), allocatable :: iwrk
! ------------------------------------------------------------------------------
    allocate(iwrk(this%nparts))
    do i = 1, this%nparts
      iwrk(i) = 0
    end do
    !
    lempty = .false.
    do i = 1, this%nvtxs
      j = this%part(i) + 1
      iwrk(j) = 1
    end do
    if (sum(iwrk) /= this%nparts) then
      lempty = .true.
    end if
    deallocate(iwrk)
    
  end subroutine metis_check_empty
  
  subroutine metis_calc_imbal(this)
! ******************************************************************************
! ******************************************************************************
!
!    SPECIFICATIONS:
! ------------------------------------------------------------------------------
!
    ! -- dummy
    class(tMetis) :: this
    ! -- local
    real(r8b), dimension(:), allocatable :: load
    integer(i4b) :: i, ip
! ------------------------------------------------------------------------------
    !
    if (.not.associated(this%totload)) allocate(this%totload)
    if (.not.associated(this%imbal))   allocate(this%imbal)
    !
    allocate(load(this%nparts))
    do ip = 1, this%nparts
      load(ip) = DZERO
    end do
    !
    do i = 1, this%nvtxs
      ip = this%part(i) + 1
      load(ip) = load(ip) + this%vwgt(i)
    end do
    this%totload = sum(load)
    do ip = 1, this%nparts
      load(ip) = load(ip)/(this%totload*this%tpwgts(ip))
    end do
    this%imbal = maxval(load)
    write(*,*) 'Load imbalance:', this%imbal
    
    deallocate(load)

  end subroutine metis_calc_imbal
  
  subroutine metis_clean(this)
! ******************************************************************************
! ******************************************************************************
!
!    SPECIFICATIONS:
! ------------------------------------------------------------------------------
!
    ! -- dummy
    class(tMetis) :: this
    ! -- local
! ------------------------------------------------------------------------------
  
    if (associated(this%nvtxs))  deallocate(this%nvtxs)
    if (associated(this%ncon))   deallocate(this%ncon)
    if (associated(this%xadj))   deallocate(this%xadj)
    if (associated(this%adjncy)) deallocate(this%adjncy)
    if (associated(this%vwgt))   deallocate(this%vwgt)
    if (associated(this%vsize))  deallocate(this%vsize)
    if (associated(this%adjwgt)) deallocate(this%adjwgt)
    if (associated(this%nparts)) deallocate(this%nparts)
    if (associated(this%tpwgts)) deallocate(this%tpwgts)
    if (associated(this%ubvec))  deallocate(this%ubvec)
    if (associated(this%opts))   deallocate(this%opts)
    if (associated(this%objval)) deallocate(this%objval)
    if (associated(this%part))   deallocate(this%part)
    !
    if (associated(this%idmap))    deallocate(this%idmap)
    if (associated(this%idmapinv)) deallocate(this%idmapinv)
    lump = .false.
  end subroutine metis_clean
  
end module metis_module
